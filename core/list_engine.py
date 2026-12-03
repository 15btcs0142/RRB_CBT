"""
Shared server-side DataTable engine: whitelisted query builder, FTS5 search with
LIKE fallback, facet loading, on-demand details, and transactional bulk actions.
"""

from dataclasses import dataclass, field
import math
import re
import sqlite3
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple


ALLOWED_PAGE_SIZES = (10, 15, 20, 25, 50, 100)
_TOKEN_CACHE_TTL_SECONDS = 600
_TOKEN_CACHE_MAX = 512
_BULK_TOKEN_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_BULK_TOKEN_LOCK = threading.Lock()


@dataclass
class FilterDef:
    """Whitelisted filter mapping from request parameter name to SQL predicate."""

    sql_expr: str
    op: str = 'eq'
    custom_fn: Optional[Callable[[str], Tuple[str, List[Any]]]] = None


@dataclass
class ListConfig:
    """Declarative configuration for a paginated admin/teacher list."""

    name: str
    title: str
    select_sql: str
    from_sql: str
    row_pk: str = 'id'
    where_sql: str = ''
    group_by_sql: str = ''
    target_id_sql: str = ''
    search_columns: Tuple[str, ...] = ()
    fts_table: str = ''
    fts_rowid_col: str = ''
    filters: Dict[str, FilterDef] = field(default_factory=dict)
    sort_columns: Dict[str, str] = field(default_factory=dict)
    default_sort: str = ''
    default_dir: str = 'asc'
    default_per_page: int = 15
    max_per_page: int = 100
    roles: Tuple[str, ...] = ('admin',)
    role_scope_fn: Optional[Callable[[Any, Any], Tuple[str, List[Any]]]] = None
    row_transform: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None
    post_page_transform: Optional[Callable[[sqlite3.Connection, List[Dict[str, Any]], Any], List[Dict[str, Any]]]] = None
    facets_fn: Optional[Callable[[Any, Any], Dict[str, Any]]] = None
    detail_fn: Optional[Callable[[Any, str, Any], Optional[Dict[str, Any]]]] = None
    bulk_handlers: Dict[str, Callable[..., Dict[str, Any]]] = field(default_factory=dict)


def clamp_per_page(raw_val: Any, default: int = 15, max_val: int = 100) -> int:
    """Parse and clamp requested rows-per-page cleanly."""
    try:
        val = int(raw_val)
    except (TypeError, ValueError):
        return default
    if val in ALLOWED_PAGE_SIZES and val <= max_val:
        return val
    return min(max(1, val), max_val)


def sanitize_fts_query(raw_q: str) -> str:
    """
    Build a syntax-safe FTS5 prefix query from arbitrary user text.
    Returns empty string if query has no tokens of >= 3 chars so short/symbol
    inputs automatically fall back to parameterized LIKE search.
    """
    tokens = re.findall(r'[\w]+', (raw_q or '').strip(), flags=re.UNICODE)
    if not tokens:
        return ''
    if not any(len(tok) >= 3 for tok in tokens):
        return ''
    return ' AND '.join(f'"{tok}"*' for tok in tokens[:8])


def _apply_filter_def(fdef: FilterDef, val: str) -> Tuple[str, List[Any]]:
    if fdef.custom_fn is not None:
        return fdef.custom_fn(val)
    op = fdef.op
    expr = fdef.sql_expr
    if op == 'eq':
        return f"{expr} = ?", [val]
    if op == 'lower_eq':
        return f"LOWER(COALESCE({expr}, '')) = LOWER(?)", [val]
    if op == 'upper_eq':
        return f"UPPER(COALESCE({expr}, '')) = UPPER(?)", [val]
    if op == 'like':
        return f"COALESCE({expr}, '') LIKE ?", [f"%{val}%"]
    if op == 'date_eq':
        return f"DATE({expr}) = DATE(?)", [val]
    if op == 'gte_dt':
        ts = f"{val} 00:00:00" if len(val) == 10 else val
        return f"{expr} >= ?", [ts]
    if op == 'lte_dt':
        ts = f"{val} 23:59:59" if len(val) == 10 else val
        return f"{expr} <= ?", [ts]
    raise ValueError(f"Unsupported filter operator: {op}")


def build_where_and_params(
    conn: sqlite3.Connection,
    cfg: ListConfig,
    params: Dict[str, Any],
    session_obj: Any = None,
    use_fts: bool = True,
) -> Tuple[str, List[Any], Dict[str, str], str]:
    """
    Build a parameterized WHERE clause shared between listing and filter-mode bulk ops.
    Returns (where_sql, sql_params, active_filters, clean_q).
    """
    clauses: List[str] = []
    sql_params: List[Any] = []
    active_filters: Dict[str, str] = {}

    if cfg.where_sql:
        clauses.append(f"({cfg.where_sql})")

    if cfg.role_scope_fn is not None and session_obj is not None:
        scope_sql, scope_params = cfg.role_scope_fn(conn, session_obj)
        if scope_sql:
            clauses.append(f"({scope_sql})")
            sql_params.extend(scope_params)

    for key, fdef in cfg.filters.items():
        raw_val = params.get(key)
        val = str(raw_val).strip() if raw_val is not None else ''
        if not val:
            continue
        frag, f_params = _apply_filter_def(fdef, val)
        if frag:
            clauses.append(f"({frag})")
            sql_params.extend(f_params)
            active_filters[key] = val

    q_clean = str(params.get('q') or '').strip()
    if q_clean:
        fts_used = False
        if use_fts and cfg.fts_table and cfg.fts_rowid_col:
            fts_expr = sanitize_fts_query(q_clean)
            if fts_expr:
                has_fts = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (cfg.fts_table,),
                ).fetchone() is not None
                if has_fts:
                    clauses.append(
                        f"{cfg.fts_rowid_col} IN (SELECT rowid FROM {cfg.fts_table} WHERE {cfg.fts_table} MATCH ?)"
                    )
                    sql_params.append(fts_expr)
                    fts_used = True
        if not fts_used and cfg.search_columns:
            like_val = f"%{q_clean}%"
            or_parts = [f"COALESCE(CAST({col} AS TEXT), '') LIKE ?" for col in cfg.search_columns]
            clauses.append("(" + " OR ".join(or_parts) + ")")
            sql_params.extend([like_val] * len(or_parts))

    where_clause = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    return where_clause, sql_params, active_filters, q_clean


def _resolve_order_by(cfg: ListConfig, raw_sort: Any, raw_dir: Any) -> Tuple[str, str, str]:
    sort_key = str(raw_sort or '').strip()
    if sort_key not in cfg.sort_columns:
        sort_key = cfg.default_sort if cfg.default_sort in cfg.sort_columns else ''
    direction = str(raw_dir or cfg.default_dir or 'asc').strip().lower()
    if direction not in ('asc', 'desc'):
        direction = 'asc'
    if not sort_key:
        return '', '', direction
    dir_sql = direction.upper()
    expr = cfg.sort_columns[sort_key]
    if '{dir}' in expr:
        order_expr = expr.replace('{dir}', dir_sql)
    else:
        order_expr = f"{expr} {dir_sql}"
    return f"ORDER BY {order_expr}", sort_key, direction


def query_list(
    conn: sqlite3.Connection,
    cfg: ListConfig,
    params: Dict[str, Any],
    session_obj: Any = None,
) -> Dict[str, Any]:
    """Execute paginated search/filter/sort query safely using whitelisted ListConfig."""
    try:
        page = max(1, int(params.get('page', 1)))
    except (TypeError, ValueError):
        page = 1
    per_page = clamp_per_page(params.get('per_page'), cfg.default_per_page, cfg.max_per_page)

    where_clause, sql_params, active_filters, q_clean = build_where_and_params(
        conn, cfg, params, session_obj=session_obj, use_fts=True
    )

    def _run_counts_and_rows(w_clause: str, w_params: List[Any]):
        if cfg.group_by_sql:
            count_sql = (
                f"SELECT COUNT(*) FROM (SELECT 1 FROM {cfg.from_sql} {w_clause} "
                f"GROUP BY {cfg.group_by_sql}) _dt_cnt"
            )
        else:
            count_sql = f"SELECT COUNT(*) FROM {cfg.from_sql} {w_clause}"
        total_cnt = conn.execute(count_sql, tuple(w_params)).fetchone()[0] or 0
        t_pages = max(1, math.ceil(total_cnt / per_page))
        eff_page = min(page, t_pages)
        offset = (eff_page - 1) * per_page

        order_sql, eff_sort, eff_dir = _resolve_order_by(
            cfg, params.get('sort'), params.get('dir')
        )
        group_sql = f"GROUP BY {cfg.group_by_sql}" if cfg.group_by_sql else ""
        rows_sql = (
            f"SELECT {cfg.select_sql} FROM {cfg.from_sql} {w_clause} "
            f"{group_sql} {order_sql} LIMIT ? OFFSET ?"
        )
        rows = conn.execute(rows_sql, tuple(w_params) + (per_page, offset)).fetchall()
        return total_cnt, t_pages, eff_page, eff_sort, eff_dir, rows

    try:
        total, total_pages, eff_page, sort_key, direction, raw_rows = _run_counts_and_rows(
            where_clause, sql_params
        )
    except sqlite3.OperationalError:
        # Graceful fallback if FTS virtual table isn't ready yet or query syntax hits edge case
        where_clause, sql_params, active_filters, q_clean = build_where_and_params(
            conn, cfg, params, session_obj=session_obj, use_fts=False
        )
        total, total_pages, eff_page, sort_key, direction, raw_rows = _run_counts_and_rows(
            where_clause, sql_params
        )

    items: List[Dict[str, Any]] = []
    for r in raw_rows:
        d = dict(r)
        if cfg.row_transform is not None:
            d = cfg.row_transform(d)
        items.append(d)

    if cfg.post_page_transform is not None and items:
        items = cfg.post_page_transform(conn, items, session_obj)

    result: Dict[str, Any] = {
        'status': 'success',
        'list': cfg.name,
        'title': cfg.title,
        'row_pk': cfg.row_pk,
        'items': items,
        'total': total,
        'page': eff_page,
        'per_page': per_page,
        'total_pages': total_pages,
        'sort': sort_key,
        'dir': direction,
        'q': q_clean,
        'filters': active_filters,
    }

    if str(params.get('include_facets', '')).lower() in ('1', 'true', 'yes') and cfg.facets_fn:
        result['facets'] = cfg.facets_fn(conn, session_obj)

    return result


def resolve_bulk_ids(
    conn: sqlite3.Connection,
    cfg: ListConfig,
    payload: Dict[str, Any],
    session_obj: Any = None,
) -> List[Any]:
    """
    Resolve target primary keys for bulk operations:
    - mode == 'ids': returns sanitized explicit ID list
    - mode == 'filter': re-queries matching IDs on the server excluding `excluded_ids`
    """
    mode = str(payload.get('mode') or 'ids').strip().lower()
    if mode == 'filter':
        raw_filters = dict(payload.get('filters') or {})
        if payload.get('q') is not None:
            raw_filters['q'] = payload.get('q')
        where_clause, sql_params, _, _ = build_where_and_params(
            conn, cfg, raw_filters, session_obj=session_obj, use_fts=True
        )
        id_col = cfg.target_id_sql or cfg.row_pk
        sql = f"SELECT DISTINCT {id_col} FROM {cfg.from_sql} {where_clause}"
        rows = conn.execute(sql, tuple(sql_params)).fetchall()
        excluded = {str(x) for x in (payload.get('excluded_ids') or []) if x is not None}
        return [r[0] for r in rows if str(r[0]) not in excluded]

    raw_ids = payload.get('ids') or []
    seen = set()
    clean_ids: List[Any] = []
    for item in raw_ids:
        if item is None or item == '':
            continue
        key = str(item)
        if key not in seen:
            seen.add(key)
            clean_ids.append(item)
    return clean_ids


def _prune_token_cache(now: float) -> None:
    expired = [k for k, (ts, _) in _BULK_TOKEN_CACHE.items() if now - ts > _TOKEN_CACHE_TTL_SECONDS]
    for k in expired:
        _BULK_TOKEN_CACHE.pop(k, None)
    if len(_BULK_TOKEN_CACHE) > _TOKEN_CACHE_MAX:
        oldest = sorted(_BULK_TOKEN_CACHE.items(), key=lambda kv: kv[1][0])[: len(_BULK_TOKEN_CACHE) - _TOKEN_CACHE_MAX]
        for k, _ in oldest:
            _BULK_TOKEN_CACHE.pop(k, None)


def execute_bulk_action(
    conn: sqlite3.Connection,
    cfg: ListConfig,
    payload: Dict[str, Any],
    actor: Dict[str, Any],
    session_obj: Any = None,
    client_ip: str = '',
) -> Tuple[Dict[str, Any], int]:
    """
    Execute a whitelisted bulk action with idempotency protection and structured summary.
    Returns (response_dict, http_status).
    """
    action = str(payload.get('action') or '').strip()
    if not action or action not in cfg.bulk_handlers:
        return {'status': 'error', 'message': f"Unsupported bulk action '{action}'."}, 400

    token = str(payload.get('token') or '').strip()
    cache_key = f"{actor.get('role','')}:{actor.get('id','')}:{cfg.name}:{action}:{token}" if token else ''
    now = time.time()
    if cache_key:
        with _BULK_TOKEN_LOCK:
            _prune_token_cache(now)
            cached = _BULK_TOKEN_CACHE.get(cache_key)
            if cached and (now - cached[0]) <= _TOKEN_CACHE_TTL_SECONDS:
                resp = dict(cached[1])
                resp['idempotent_replay'] = True
                return resp, 200

    target_ids = resolve_bulk_ids(conn, cfg, payload, session_obj=session_obj)
    if not target_ids:
        return {
            'status': 'error',
            'done': 0,
            'skipped': 0,
            'failed': 0,
            'total_requested': 0,
            'errors': [],
            'message': 'No matching rows selected.',
        }, 400

    handler = cfg.bulk_handlers[action]
    summary = handler(conn, target_ids, payload.get('params') or {}, actor, client_ip=client_ip)
    done = int(summary.get('done', 0))
    skipped = int(summary.get('skipped', 0))
    failed = int(summary.get('failed', 0))
    errors = list(summary.get('errors') or [])[:25]
    status = 'error' if (done == 0 and failed > 0) else ('partial' if failed > 0 else 'success')

    result = {
        'status': status,
        'action': action,
        'done': done,
        'skipped': skipped,
        'failed': failed,
        'total_requested': len(target_ids),
        'errors': errors,
        'message': summary.get('message') or f"{done} processed, {skipped} skipped, {failed} failed.",
    }

    if cache_key:
        with _BULK_TOKEN_LOCK:
            _BULK_TOKEN_CACHE[cache_key] = (time.time(), result)

    return result, 200

"use client";

import { useMemo, useState, type ReactNode } from "react";

type Props<T> = {
  title: string;
  hint?: string;
  items: T[];
  empty: string;
  searchText?: (item: T) => string;
  pageSize?: number;
  extra?: ReactNode;
  children: (pageItems: T[]) => ReactNode;
};

export function BrowserPanel<T>({ title, hint, items, empty, searchText, pageSize = 8, extra, children }: Props<T>) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const filtered = useMemo(() => {
    const text = query.trim().toLowerCase();
    if (!text || !searchText) return items;
    return items.filter((item) => searchText(item).toLowerCase().includes(text));
  }, [items, query, searchText]);
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, pages - 1);
  const pageItems = filtered.slice(safePage * pageSize, safePage * pageSize + pageSize);

  return (
    <section className="card stack">
      <button
        type="button"
        className="fold-head"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span>
          <strong>{title}</strong>
          <span className="muted"> {items.length}</span>
        </span>
        <span className="muted">{open ? "收起" : "浏览"}</span>
      </button>
      {open && (
        <div className="stack">
          {hint && <p className="muted">{hint}</p>}
          {extra}
          {searchText && items.length > 0 && (
            <input
              value={query}
              placeholder="搜索名称"
              onChange={(event) => {
                setQuery(event.target.value);
                setPage(0);
              }}
            />
          )}
          {pageItems.length === 0 ? <p className="muted">{empty}</p> : children(pageItems)}
          {filtered.length > pageSize && (
            <div className="row">
              <button type="button" className="small" disabled={safePage <= 0} onClick={() => setPage(safePage - 1)}>上一页</button>
              <span className="muted">{safePage + 1} / {pages}</span>
              <button type="button" className="small" disabled={safePage >= pages - 1} onClick={() => setPage(safePage + 1)}>下一页</button>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

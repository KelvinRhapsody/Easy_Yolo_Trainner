"use client";

import { useMemo, useState } from "react";
import type { FolderItem } from "@/lib/types";

type GroupBy = "day" | "month" | "kind";
type SortBy = "date-desc" | "date-asc" | "name" | "count";

const GROUP_LABEL: Record<GroupBy, string> = {
  day: "按日期",
  month: "按月份",
  kind: "按类型",
};

export function DatasetPicker({
  folders,
  selected,
  onChange,
}: {
  folders: FolderItem[];
  selected: string[];
  onChange: (ids: string[]) => void;
}) {
  const [groupBy, setGroupBy] = useState<GroupBy>("day");
  const [sortBy, setSortBy] = useState<SortBy>("date-desc");
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState<Record<string, boolean>>({});

  const visible = useMemo(() => {
    const text = query.trim().toLowerCase();
    const rows = text ? folders.filter((folder) => folder.name.toLowerCase().includes(text)) : folders;
    const dated = [...rows].sort((a, b) => compare(a, b, sortBy));
    return dated;
  }, [folders, query, sortBy]);

  const groups = useMemo(() => {
    const map = new Map<string, FolderItem[]>();
    for (const folder of visible) {
      const key = groupKey(folder, groupBy);
      const list = map.get(key) || [];
      list.push(folder);
      map.set(key, list);
    }
    return [...map.entries()];
  }, [visible, groupBy]);

  const selectedCount = selected.length;
  const selectedImages = folders
    .filter((folder) => selected.includes(folder.id))
    .reduce((sum, folder) => sum + folder.confirmed_count, 0);

  function toggle(id: string) {
    onChange(selected.includes(id) ? selected.filter((item) => item !== id) : [...selected, id]);
  }

  function toggleGroup(items: FolderItem[]) {
    const ids = items.map((folder) => folder.id);
    const allOn = ids.every((id) => selected.includes(id));
    onChange(allOn ? selected.filter((id) => !ids.includes(id)) : [...new Set([...selected, ...ids])]);
  }

  return (
    <div className="picker">
      <div className="row picker-tools">
        <input value={query} placeholder="搜索训练集" onChange={(event) => setQuery(event.target.value)} />
        <select value={groupBy} onChange={(event) => setGroupBy(event.target.value as GroupBy)} aria-label="分组">
          <option value="day">按日期折叠</option>
          <option value="month">按月份折叠</option>
          <option value="kind">按类型折叠</option>
        </select>
        <select value={sortBy} onChange={(event) => setSortBy(event.target.value as SortBy)} aria-label="排序">
          <option value="date-desc">日期从新到旧</option>
          <option value="date-asc">日期从旧到新</option>
          <option value="name">名称</option>
          <option value="count">已确认张数</option>
        </select>
        <button type="button" className="small" onClick={() => onChange(visible.map((folder) => folder.id))}>全选当前</button>
        <button type="button" className="small" onClick={() => onChange([])}>清空</button>
      </div>
      <p className="muted">已勾选 {selectedCount} 个文件夹，共 {selectedImages} 张已确认。不勾选则使用全部已确认图片。</p>
      <div className="picker-groups">
        {groups.length === 0 && <p className="muted">没有匹配的训练集。</p>}
        {groups.map(([key, items]) => {
          const folded = closed[key] ?? true;
          const ids = items.map((folder) => folder.id);
          const checked = ids.every((id) => selected.includes(id));
          const partial = !checked && ids.some((id) => selected.includes(id));
          return (
            <div className="picker-group" key={key}>
              <div className="picker-group-head">
                <label className="row">
                  <input
                    type="checkbox"
                    checked={checked}
                    ref={(node) => {
                      if (node) node.indeterminate = partial;
                    }}
                    onChange={() => toggleGroup(items)}
                  />
                  <strong>{groupTitle(key, groupBy)}</strong>
                  <span className="muted">{items.length}</span>
                </label>
                <button type="button" className="small ghost" onClick={() => setClosed((current) => ({ ...current, [key]: !folded }))}>
                  {folded ? "展开" : "折叠"}
                </button>
              </div>
              {!folded && (
                <div className="stack">
                  {items.map((folder) => (
                    <label className="picker-row" key={folder.id}>
                      <input type="checkbox" checked={selected.includes(folder.id)} onChange={() => toggle(folder.id)} />
                      <span className="picker-name">{folder.name}</span>
                      <span className={`pill ${folder.archived ? "confirmed" : "muted"}`}>{folder.archived ? "归档" : "工作中"}</span>
                      <span className="muted">{folder.confirmed_count} 张</span>
                      <span className="muted">{folder.created_at.slice(0, 10)}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function compare(a: FolderItem, b: FolderItem, sortBy: SortBy) {
  if (sortBy === "name") return a.name.localeCompare(b.name, "zh");
  if (sortBy === "count") return b.confirmed_count - a.confirmed_count;
  const left = Date.parse(a.created_at);
  const right = Date.parse(b.created_at);
  return sortBy === "date-asc" ? left - right : right - left;
}

function groupKey(folder: FolderItem, groupBy: GroupBy) {
  if (groupBy === "kind") return folder.archived ? "archive" : "working";
  const day = folder.created_at.slice(0, 10);
  return groupBy === "month" ? day.slice(0, 7) : day;
}

function groupTitle(key: string, groupBy: GroupBy) {
  if (groupBy === "kind") return key === "archive" ? "归档" : "仍在标注";
  return key;
}

export { GROUP_LABEL };

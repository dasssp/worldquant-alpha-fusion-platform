"use client";

import { useMemo, useState, useRef, useEffect } from "react";
import { text, type JsonMap } from "../lib/api";

type Column = { key: string; label: string; wide?: boolean; full?: boolean; format?: (value: unknown, row: JsonMap) => string };

type Props = {
  rows: JsonMap[]; columns: Column[];
  empty?: string; height?: number;
  sortable?: boolean; selectable?: boolean;
  selectedIds?: Set<number | string>;
  onSelectionChange?: (ids: Set<number | string>) => void;
  rowIdKey?: string;
};

export function DataTable({
  rows, columns, empty = "暂无数据", height = 360,
  sortable = true, selectable = false, selectedIds, onSelectionChange, rowIdKey
}: Props) {
  const [sortKey, setSortKey] = useState<string>("");
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [globalSearch, setGlobalSearch] = useState("");
  const [colSearch, setColSearch] = useState<Record<string, string>>({});
  const [openCol, setOpenCol] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => { if (openCol && inputRef.current) inputRef.current.focus(); }, [openCol]);

  const getRowId = (row: JsonMap, idx: number) =>
    String(rowIdKey ? row[rowIdKey] : (row.candidate_id ?? row.result_id ?? row.id ?? idx));

  const setColSearchVal = (key: string, value: string) => {
    if (value) setColSearch({ ...colSearch, [key]: value });
    else { const n = { ...colSearch }; delete n[key]; setColSearch(n); }
  };

  const handleSort = (key: string) => {
    if (sortKey === key) { if (sortDir === "asc") setSortDir("desc"); else { setSortKey(""); setSortDir("asc"); } }
    else { setSortKey(key); setSortDir("asc"); }
  };

  const filtered = useMemo(() => {
    let r = rows;
    const q = globalSearch.toLowerCase();
    if (q) r = r.filter(row => columns.some(c => String(c.format?.(row[c.key], row) ?? text(row[c.key])).toLowerCase().includes(q)));
    for (const [ck, cv] of Object.entries(colSearch)) {
      const cq = cv.toLowerCase();
      if (cq) r = r.filter(row => String(columns.find(c => c.key === ck)?.format?.(row[ck], row) ?? text(row[ck])).toLowerCase().includes(cq));
    }
    return r;
  }, [rows, globalSearch, colSearch, columns]);

  const sorted = useMemo(() => {
    if (!sortKey) return filtered;
    return [...filtered].sort((a, b) => {
      const va = a[sortKey], vb = b[sortKey];
      if (va == null && vb == null) return 0; if (va == null) return 1; if (vb == null) return -1;
      const na = Number(va), nb = Number(vb);
      if (!isNaN(na) && !isNaN(nb)) return sortDir === "asc" ? na - nb : nb - na;
      return sortDir === "asc" ? String(va).localeCompare(String(vb)) : String(vb).localeCompare(String(va));
    });
  }, [filtered, sortKey, sortDir]);

  if (!rows.length) return <div className="empty">{empty}</div>;

  return (
    <div>
      {/* top bar: global + active filters */}
      <div style={{ display: "flex", gap: 6, marginBottom: 6, alignItems: "center", flexWrap: "wrap" }}>
        <input type="text" placeholder="搜索…" value={globalSearch} onChange={(e) => setGlobalSearch(e.target.value)}
          style={{ flex: "0 0 160px", minHeight: 28, fontSize: "0.82em", border: "1px solid #d0d0d0", borderRadius: 4, padding: "2px 8px" }} />
        {Object.entries(colSearch).filter(([,v]) => v).map(([k, v]) => (
          <span key={k} onClick={() => setColSearchVal(k, "")} style={{
            cursor: "pointer", background: "#e8f5e9", border: "1px solid #a5d6a7", borderRadius: 3,
            padding: "0 6px", fontSize: "0.76em", color: "#2e7d32", lineHeight: "22px"
          }}>{columns.find(c => c.key === k)?.label}:「{v}」 ×</span>
        ))}
      </div>

      <div className="tableWrap" style={{ maxHeight: height }}>
        <table>
          <thead>
            <tr>
              {selectable && <th style={{ width: 32 }}><input type="checkbox" checked={!!(selectedIds && rows.length > 0 && rows.every((r, i) => selectedIds.has(getRowId(r, i))))} onChange={(e) => onSelectionChange?.(e.target.checked ? new Set(rows.map((r, i) => getRowId(r, i))) : new Set())} /></th>}
              {columns.map(col => (
                <th key={col.key} className={`${col.wide ? "wide" : ""} ${col.full ? "full" : ""}`} style={colSearch[col.key] ? { borderBottom: "2px solid var(--teal)" } : undefined}>
                  <span onClick={() => sortable && handleSort(col.key)} style={sortable ? { cursor: "pointer" } : undefined}>
                    {col.label}{sortKey === col.key ? (sortDir === "asc" ? " ▲" : " ▼") : ""}
                  </span>
                  <button onClick={(e) => { e.stopPropagation(); setOpenCol(openCol === col.key ? null : col.key); }} title="搜索此列" style={{
                    marginLeft: 4, padding: "0 3px", minHeight: 16, border: "none", borderRadius: 2,
                    background: colSearch[col.key] ? "#e6f3f1" : "transparent", cursor: "pointer",
                    fontSize: "0.6em", color: colSearch[col.key] ? "var(--teal)" : "#ccc", verticalAlign: "middle"
                  }}>🔍</button>
                </th>
              ))}
            </tr>
            {/* per-column search row */}
            {openCol && (
              <tr style={{ background: "#fafafa" }}>
                <td colSpan={columns.length + (selectable ? 1 : 0)} style={{ padding: "3px 8px" }}>
                  <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                    <span style={{ fontSize: "0.8em", color: "#666", whiteSpace: "nowrap" }}>
                      搜索「{columns.find(c => c.key === openCol)?.label}」:
                    </span>
                    <input
                      ref={inputRef}
                      type="text"
                      placeholder="输入关键词…"
                      value={colSearch[openCol] || ""}
                      onChange={(e) => setColSearchVal(openCol, e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Escape") setOpenCol(null); }}
                      style={{ flex: 1, maxWidth: 200, minHeight: 26, fontSize: "0.82em", border: "1px solid #d0d0d0", borderRadius: 3, padding: "2px 6px" }}
                    />
                    <button onClick={() => setOpenCol(null)} style={{ fontSize: "0.75em", padding: "1px 6px", minHeight: 22, color: "#999" }}>关闭</button>
                  </div>
                </td>
              </tr>
            )}
          </thead>
          <tbody>
            {sorted.map((row, i) => {
              const rid = getRowId(row, i);
              return (
                <tr key={`${rid}_${i}`} style={selectedIds?.has(rid) ? { background: "#e8f5e9" } : undefined}>
                  {selectable && <td style={{ width: 32 }}><input type="checkbox" checked={selectedIds?.has(rid) ?? false} onChange={(e) => { const n = new Set(selectedIds || []); e.target.checked ? n.add(rid) : n.delete(rid); onSelectionChange?.(n); }} /></td>}
                  {columns.map(col => {
                    const d = col.format?.(row[col.key], row) ?? text(row[col.key]);
                    return <td key={col.key} className={`${col.wide ? "wide" : ""} ${col.full ? "full" : ""}`} title={d}>{d}</td>;
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div style={{ fontSize: "0.72em", color: "#999", marginTop: 4 }}>
        {filtered.length} 条{filtered.length !== rows.length ? ` / ${rows.length}` : ""}{sortKey ? ` · ${columns.find(c => c.key === sortKey)?.label}${sortDir === "asc" ? "↑" : "↓"}` : ""}
      </div>
    </div>
  );
}

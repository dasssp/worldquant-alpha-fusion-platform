"use client";

export function JsonBlock({ value }: { value: unknown }) {
  if (value === undefined) return null;
  return <pre className="jsonBlock">{JSON.stringify(value, null, 2)}</pre>;
}

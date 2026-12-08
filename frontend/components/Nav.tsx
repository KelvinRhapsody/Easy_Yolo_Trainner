"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

export function Nav() {
  const path = usePathname();
  return (
    <header className="topbar">
      <Link href="/" className="brand">
        <span className="mark">Yo</span>
        <span>
          <strong>标注训练台</strong>
          <small>YOLO 半自动</small>
        </span>
      </Link>
      <nav className="topnav">
        <Link href="/" className={path === "/" ? "active" : ""}>
          资料集
        </Link>
        <a href="http://127.0.0.1:8000/docs" target="_blank" rel="noreferrer">
          API 文件
        </a>
      </nav>
    </header>
  );
}

export function DatasetTabs({ id, name }: { id: string; name: string }) {
  const path = usePathname();
  const tabs = [
    { href: `/datasets/${id}`, label: "资料" },
    { href: `/datasets/${id}/annotate`, label: "标注" },
    { href: `/datasets/${id}/train`, label: "训练" },
  ];
  return (
    <div className="subhead">
      <div>
        <p className="eyebrow">资料集</p>
        <h1>{name}</h1>
      </div>
      <nav className="tabs">
        {tabs.map((tab) => (
          <Link key={tab.href} href={tab.href} className={path === tab.href ? "tab active" : "tab"}>
            {tab.label}
          </Link>
        ))}
      </nav>
    </div>
  );
}

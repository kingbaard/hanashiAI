"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BookOpen, GraduationCap, History, House, MessagesSquare, Settings } from "lucide-react";

const ITEMS = [
  { href: "/", label: "Home", Icon: House },
  { href: "/practice", label: "Practice", Icon: MessagesSquare },
  { href: "/history", label: "History", Icon: History },
  { href: "/study", label: "Study", Icon: GraduationCap },
  { href: "/dictionary", label: "Dictionary", Icon: BookOpen },
  { href: "/settings", label: "Settings", Icon: Settings },
] as const;

/** Main navigation: a left rail on desktop, a bar at the bottom on small screens. */
export function SideNav() {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="side-nav">
      <ul>
        {ITEMS.map(({ href, label, Icon }) => (
          <li key={href}>
            <Link href={href} aria-current={pathname === href ? "page" : undefined}>
              <Icon aria-hidden="true" size={20} strokeWidth={1.9} />
              <span>{label}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}

import {
  CalendarDays,
  CreditCard,
  FolderOpen,
  House,
  MessageCircle,
  Palette,
  Settings,
  type LucideIcon,
} from "lucide-react";

export type NavKey = "home" | "projects" | "calendar" | "brand" | "coach" | "billing" | "settings";

export interface NavItem {
  key: NavKey;
  href: string;
  icon: LucideIcon;
}

export const NAV_ITEMS: readonly NavItem[] = [
  { key: "home", href: "/home", icon: House },
  { key: "projects", href: "/projects", icon: FolderOpen },
  { key: "calendar", href: "/calendar", icon: CalendarDays },
  { key: "brand", href: "/brand", icon: Palette },
  { key: "coach", href: "/coach", icon: MessageCircle },
  { key: "billing", href: "/billing", icon: CreditCard },
  { key: "settings", href: "/settings", icon: Settings },
];

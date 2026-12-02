import {
  ArrowLeftRight,
  Blocks,
  Bot,
  Briefcase,
  CandlestickChart,
  Inbox,
  LineChart,
  Newspaper,
  Radio,
  Shield,
  Sparkles,
  UserRound,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  description: string;
  shortcut: string;
  admin?: boolean;
  mobile?: boolean;
}

export const NAV: NavItem[] = [
  { href: "/", label: "Copilot", icon: Sparkles, description: "AI research assistant", shortcut: "G H", mobile: true },
  { href: "/build", label: "Build", icon: Blocks, description: "Strategies & backtests", shortcut: "G B", mobile: true },
  { href: "/agents", label: "Agents", icon: Bot, description: "Thesis agents & desks", shortcut: "G E" },
  { href: "/deployments", label: "Live", icon: Radio, description: "Running strategies", shortcut: "G L" },
  { href: "/trade", label: "Trade", icon: ArrowLeftRight, description: "Order ticket, paper or your broker", shortcut: "G T", mobile: true },
  { href: "/analysis/charts", label: "Charts", icon: CandlestickChart, description: "Charting terminal", shortcut: "G C" },
  { href: "/analysis", label: "Analysis", icon: LineChart, description: "Dashboards & scanners", shortcut: "G A", mobile: true },
  { href: "/news", label: "News", icon: Newspaper, description: "Markets & announcements", shortcut: "G N" },
  { href: "/portfolio", label: "Portfolio", icon: Briefcase, description: "Holdings & positions", shortcut: "G P", mobile: true },
  { href: "/action-center", label: "Action centre", icon: Inbox, description: "Approve webhook orders", shortcut: "G O" },
  { href: "/profile", label: "Profile", icon: UserRound, description: "Account, brokers, billing", shortcut: "G U", mobile: true },
  { href: "/admin", label: "Admin", icon: Shield, description: "Operations console", shortcut: "G X", admin: true },
];

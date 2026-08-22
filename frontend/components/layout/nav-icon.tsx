import {
  Download,
  Globe,
  LayoutDashboard,
  ScrollText,
  Search,
  SearchCode,
  Server,
  Settings,
  Tags,
  Users,
  type LucideIcon,
} from "lucide-react";

import type { NavIcon as NavIconName } from "@/lib/navigation";

/**
 * Resolves the icon names used by the navigation structure to Lucide
 * components (design architecture.txt section 52). Keeping the map here lets
 * lib/navigation.ts stay JSX-free and importable from server components.
 */
const ICONS: Record<NavIconName, LucideIcon> = {
  LayoutDashboard,
  Server,
  Search,
  Users,
  Tags,
  SearchCode,
  Globe,
  Download,
  ScrollText,
  Settings,
};

export function NavIcon({
  name,
  className,
}: {
  readonly name: NavIconName;
  readonly className?: string;
}) {
  const Icon = ICONS[name];
  return <Icon className={className} aria-hidden="true" />;
}

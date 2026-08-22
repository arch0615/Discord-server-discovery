import { Badge } from "@/components/ui/badge";
import type { KeywordType } from "@/lib/api/types";

/**
 * Labels for the roles a keyword plays in query generation
 * (design architecture.txt section 31).
 */
const LABELS: Record<KeywordType, string> = {
  primary: "Primary",
  related: "Related",
  industry: "Industry",
  company: "Company",
  community: "Community",
  geographic: "Geographic",
  discord: "Discord",
};

export const KEYWORD_TYPES = Object.keys(LABELS) as KeywordType[];

export function keywordTypeLabel(type: KeywordType): string {
  return LABELS[type];
}

export function KeywordTypeBadge({ type }: { readonly type: KeywordType }) {
  return (
    <Badge variant="secondary" className="font-normal">
      {LABELS[type]}
    </Badge>
  );
}

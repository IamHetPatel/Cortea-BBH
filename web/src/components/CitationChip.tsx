import { FileText, Hash, User } from "lucide-react";

type CitationKind = "entry" | "document" | "person" | "file";

export function CitationChip({
  value,
  kind = "entry",
  onClick,
}: {
  value: string;
  kind?: CitationKind;
  onClick?: () => void;
}) {
  const Icon =
    kind === "person" ? User : kind === "document" || kind === "file" ? FileText : Hash;
  const variant = kind === "person" ? "citation-chip--person" : "";

  if (onClick) {
    return (
      <button
        type="button"
        onClick={onClick}
        className={`citation-chip ${variant}`}
        title={`Inspect ${kind}: ${value}`}
      >
        <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
        <span className="truncate">{value}</span>
      </button>
    );
  }

  return (
    <span className={`citation-chip ${variant} cursor-default`} title={value}>
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span className="truncate">{value}</span>
    </span>
  );
}

"use client";

import type { Arena } from "../lib/protocol";
import Icon from "./line-icon";
import DropdownSelect, { type DropdownOption } from "./dropdown-select";
import { modelBrand } from "../lib/model-brand";
import Image from "next/image";

function ModelLogo({ arena }: { arena: Arena }) {
  const brand = modelBrand(arena);
  return <span aria-hidden="true" className="flex h-9 w-9 shrink-0 items-center justify-center rounded-control border border-line bg-inset">
    {brand ? <Image src={`/model-logos/${brand.logo}.svg`} alt="" width={22} height={22} unoptimized className={`h-5 w-5 ${["openai", "anthropic", "grok"].includes(brand.logo) ? "brightness-0 invert" : ""}`} />
      : <Icon name={arena.id === "quick" ? "bolt" : "chip"} className="h-5 w-5 text-ink-muted" />}
  </span>;
}

export function providedModelOption(arena: Arena, value = arena.id): DropdownOption {
  const [author, ...name] = arena.display_name.split(": ");
  return {
    value,
    label: name.length ? name.join(": ") : arena.display_name,
    detail: arena.id === "quick" ? "Find an available provided model" : name.length ? author : modelBrand(arena)?.name ?? "Provided model",
    icon: <ModelLogo arena={arena} />,
  };
}

export default function ModelPicker({ arenas, value, locked, queueLabel, placeholder, onChange }: {
  arenas: Arena[]; value: string; locked: boolean; queueLabel?: string; placeholder: string; onChange: (id: string) => void;
}) {
  return <DropdownSelect label="AI model" groups={[{ options: arenas.map(arena => providedModelOption(arena)) }]}
    value={value} disabled={locked} displayValue={queueLabel} placeholder={placeholder} onChange={onChange} />;
}

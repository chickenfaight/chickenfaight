"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import Icon from "./line-icon";

export type DropdownOption = {
  value: string;
  label: string;
  detail?: string;
  icon?: ReactNode;
  disabled?: boolean;
};

export type DropdownGroup = {
  label?: string;
  options: DropdownOption[];
};

function OptionContent({ option }: { option: DropdownOption }) {
  return <>
    {option.icon}
    <span className="min-w-0 flex-1 wrap-anywhere">
      <span className="block text-sm font-semibold">{option.label}</span>
      {option.detail && <span className="mt-1 block text-xs text-ink-muted">{option.detail}</span>}
    </span>
  </>;
}

export default function DropdownSelect({
  label, labelClassName = "eyebrow mb-2 block", groups, value, onChange, placeholder,
  disabled = false, displayValue, compact = false, className = "",
}: {
  label: string;
  labelClassName?: string;
  groups: DropdownGroup[];
  value: string;
  onChange: (value: string) => void;
  placeholder: string;
  disabled?: boolean;
  displayValue?: string;
  compact?: boolean;
  className?: string;
}) {
  const id = useId();
  const trigger = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const prefix = useRef("");
  const typedAt = useRef(0);
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState<string | null>(null);
  const options = groups.flatMap(group => group.options);
  const enabled = options.filter(option => !option.disabled);
  const selected = options.find(option => option.value === value);
  const locked = disabled || options.length === 0;
  const optionId = (key: string) => `${id}-option-${encodeURIComponent(key)}`;

  useEffect(() => {
    const element = popup.current;
    if (locked) element?.hidePopover();
  }, [locked]);

  useEffect(() => {
    if (!open) return;
    const element = popup.current;
    const close = () => element?.hidePopover();
    window.addEventListener("resize", close);
    return () => window.removeEventListener("resize", close);
  }, [open]);

  function move(option: DropdownOption | undefined) {
    if (!option) return;
    setActive(option.disabled ? null : option.value);
    document.getElementById(optionId(option.value))?.scrollIntoView({ block: "nearest" });
  }

  function show(initial = enabled.find(option => option.value === value) ?? enabled[0] ?? options[0]) {
    const element = popup.current;
    const anchor = trigger.current?.getBoundingClientRect();
    if (locked || !initial || !element || !anchor) return;
    const below = window.innerHeight - anchor.bottom - 12;
    const above = anchor.top - 12;
    const opensBelow = below >= Math.min(360, above);
    element.style.left = `${anchor.left}px`;
    element.style.width = `${anchor.width}px`;
    element.style.maxHeight = `${Math.min(360, Math.max(below, above))}px`;
    element.style.top = opensBelow ? `${anchor.bottom + 6}px` : "auto";
    element.style.bottom = opensBelow ? "auto" : `${window.innerHeight - anchor.top + 6}px`;
    prefix.current = "";
    element.showPopover();
    setOpen(true);
    move(initial);
  }

  function choose(option: DropdownOption | undefined) {
    if (locked || !option || option.disabled) return;
    popup.current?.hidePopover();
    trigger.current?.focus();
    if (option.value !== value) onChange(option.value);
  }

  function keyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (locked) return;
    const index = enabled.findIndex(option => option.value === active);
    switch (event.key) {
      case "Home":
      case "End": {
        event.preventDefault();
        const option = event.key === "Home" ? enabled[0] : enabled.at(-1);
        if (open) move(option); else show(option);
        return;
      }
      case "ArrowDown":
      case "ArrowUp": {
        event.preventDefault();
        if (!open) show();
        else move(enabled[Math.max(0, Math.min(enabled.length - 1, index + (event.key === "ArrowDown" ? 1 : -1)))]);
        return;
      }
      case "Enter":
      case " ":
        event.preventDefault();
        if (open) choose(enabled[index]); else show();
        return;
      case "Escape":
        if (open) event.preventDefault();
        popup.current?.hidePopover();
        return;
      case "Tab":
        popup.current?.hidePopover();
        return;
    }
    if (event.key.length !== 1 || event.metaKey || event.ctrlKey || event.altKey) return;
    event.preventDefault();
    if (!open) show();
    prefix.current = event.timeStamp - typedAt.current > 700 ? event.key : prefix.current + event.key;
    typedAt.current = event.timeStamp;
    const query = prefix.current.toLowerCase();
    move(enabled.find(option => `${option.label} ${option.detail ?? ""}`.toLowerCase().startsWith(query)));
  }

  function renderOption(option: DropdownOption) {
    return <div key={option.value} id={optionId(option.value)} role="option" aria-selected={option.value === value}
      aria-disabled={option.disabled || undefined} data-value={option.value}
      onPointerMove={event => { if (!option.disabled && (event.movementX || event.movementY)) setActive(option.value); }}
      onMouseDown={event => event.preventDefault()} onClick={() => choose(option)}
      className={`flex items-center justify-between gap-4 rounded-control px-3 py-3 ${option.disabled ? "opacity-60" : "cursor-pointer"} ${option.value === active && !option.disabled ? "bg-surface-raised outline outline-1 -outline-offset-1 outline-line-strong" : ""} ${option.value === value ? "text-accent-ink" : ""}`}>
      <OptionContent option={option} />
      {option.value === value && <span aria-hidden="true" className="text-xs font-semibold">Selected</span>}
    </div>;
  }

  return <div className={className}>
    <label id={`${id}-label`} htmlFor={`${id}-trigger`} className={labelClassName}>{label}</label>
    <button ref={trigger} id={`${id}-trigger`} type="button" role="combobox" aria-labelledby={`${id}-label`}
      aria-haspopup="listbox" aria-controls={id} aria-expanded={open} aria-disabled={locked}
      aria-activedescendant={open && enabled.some(option => option.value === active) && active !== null ? optionId(active) : undefined}
      data-value={value} onKeyDown={keyDown} onClick={() => { if (open) popup.current?.hidePopover(); else show(); }}
      className={`focus-ring flex w-full items-center justify-between gap-3 rounded-control border border-line-strong bg-inset text-left transition-colors interactive:hover:border-ink-faint aria-disabled:opacity-60 ${compact ? "min-h-11 px-3 py-2" : "min-h-20 px-4 py-3"}`}>
      {displayValue === undefined && selected
        ? <OptionContent option={selected} />
        : <span className="block min-w-0 flex-1 wrap-anywhere text-sm font-semibold">{displayValue ?? placeholder}</span>}
      <Icon name="chevron" className="h-4 w-4 shrink-0 text-ink-muted" />
    </button>
    <div ref={popup} id={id} popover="auto" role="listbox" aria-labelledby={`${id}-label`}
      onToggle={event => setOpen(event.newState === "open")}
      className="dropdown-surface fixed inset-auto">
      {groups.map(group => group.label ? <div role="group" key={group.label} aria-label={group.label}>
        <p aria-hidden="true" className="px-3 pt-2 pb-1 text-xs font-semibold text-ink-muted">{group.label}</p>
        {group.options.map(renderOption)}
      </div> : group.options.map(renderOption))}
    </div>
  </div>;
}

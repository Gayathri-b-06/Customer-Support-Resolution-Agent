import { useRef, useState, type KeyboardEvent } from "react";
import type { ReactNode } from "react";

export type TabItem = { id: string; label: string; count?: number; content: ReactNode };
type TabsProps = {
  tabs: readonly TabItem[];
  label: string;
  selectedId?: string;
  onSelect?: (id: string) => void;
};

export function Tabs({ tabs, label, selectedId, onSelect }: TabsProps) {
  const [internalSelected, setInternalSelected] = useState(tabs[0]?.id ?? "");
  const selected = selectedId ?? internalSelected;
  const refs = useRef<Array<HTMLButtonElement | null>>([]);
  const activeIndex = Math.max(0, tabs.findIndex((tab) => tab.id === selected));
  function select(id: string) {
    if (selectedId === undefined) setInternalSelected(id);
    onSelect?.(id);
  }
  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next = index;
    if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
    else if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = tabs.length - 1;
    else return;
    event.preventDefault();
    const tab = tabs[next];
    if (tab) select(tab.id);
    refs.current[next]?.focus();
  }
  const current = tabs[activeIndex];
  return <div className="shared-tabs">
    <div className="tabs-list" role="tablist" aria-label={label}>
      {tabs.map((tab, index) => <button
        key={tab.id} ref={(element) => { refs.current[index] = element; }}
        id={`tab-${tab.id}`} type="button" role="tab" aria-selected={tab.id === selected}
        aria-label={tab.count !== undefined ? `${tab.label}, ${tab.count}` : undefined}
        aria-controls={`panel-${tab.id}`} tabIndex={tab.id === selected ? 0 : -1}
        onClick={() => select(tab.id)} onKeyDown={(event) => onKeyDown(event, index)}
      >{tab.label}{tab.count !== undefined && <span className="tab-count" aria-label={`${tab.count} items`}>{tab.count}</span>}</button>)}
    </div>
    {current && <div role="tabpanel" id={`panel-${current.id}`} aria-labelledby={`tab-${current.id}`} tabIndex={0}>{current.content}</div>}
  </div>;
}

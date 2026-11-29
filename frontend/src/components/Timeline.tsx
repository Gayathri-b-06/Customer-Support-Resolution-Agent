import type { RunEventItem } from "../api/generated";
import { DateText } from "./DateText";

export function Timeline({ events, animateEventId }: { events: RunEventItem[]; animateEventId?: string }) {
  if (events.length === 0) return <ol className="timeline" aria-label="Activity timeline" />;
  return <ol className="timeline" aria-label="Activity timeline">
    {events.map((event, index) => <li className={`${index === events.length - 1 ? "timeline-item timeline-item--current" : "timeline-item"}${event.id === animateEventId ? " timeline-item--arriving" : ""}`} key={event.id}>
      <span className="timeline-dot" aria-hidden="true" />
      <div><p>{event.label}</p><DateText value={event.created_at} /></div>
    </li>)}
  </ol>;
}

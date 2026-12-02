import type { RunEventItem } from "../api/generated";
import { DateText } from "./DateText";

const GENERIC_EVENT_LABEL = "Activity recorded";

export function Timeline({ events, animateEventId }: { events: RunEventItem[]; animateEventId?: string }) {
  if (events.length === 0) return <ol className="timeline" aria-label="Activity timeline" />;
  const orderedEvents = [...events].sort((left, right) =>
    Date.parse(left.created_at) - Date.parse(right.created_at) || left.id.localeCompare(right.id),
  );
  return <ol className="timeline" aria-label="Activity timeline">
    {orderedEvents.map((event, index) => <li className={`${index === orderedEvents.length - 1 ? "timeline-item timeline-item--current" : "timeline-item"}${event.id === animateEventId ? " timeline-item--arriving" : ""}`} key={event.id}>
      <span className="timeline-dot" aria-hidden="true" />
      <div><p>{event.label.trim() ? event.label : GENERIC_EVENT_LABEL}</p><DateText value={event.created_at} /></div>
    </li>)}
  </ol>;
}

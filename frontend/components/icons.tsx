// App icon set: one family, drawn for H-Connect (staff app, Employee Portal
// and Supplier Portal). Replaces lucide-react everywhere.
//
// Rules every glyph follows: a 24px grid with a 3px safe margin, open line
// forms, round caps and joins, 1.5–2px corner radii, no fills. The stroke is
// optically constant: it is set so the drawn line is ~1.3px whatever the icon
// size, so a 12px status icon and a 20px menu icon read as the same weight.
//
// Exports keep the lucide-react names the portal already used, so a file
// switches by changing only its import path. Props mirror lucide's
// (size, strokeWidth, className, aria-*); strokeWidth is accepted but the
// family's optical weight wins, which is the point of a consistent set.
import type { ReactNode, SVGProps } from "react";

export type IconProps = Omit<SVGProps<SVGSVGElement>, "ref"> & {
  size?: number | string;
  strokeWidth?: number | string;
  absoluteStrokeWidth?: boolean;
};

const LINE_PX = 1.3;

function make(name: string, body: ReactNode) {
  function Icon({ size = 24, strokeWidth: _ignored, absoluteStrokeWidth: _abs, className, color, style, ...rest }: IconProps) {
    const px = typeof size === "number" ? size : parseFloat(String(size)) || 24;
    const sw = Math.min(2.2, Math.max(1.35, (LINE_PX * 24) / px));
    const labelled = rest["aria-label"] != null || rest.role === "img";
    return (
      <svg
        xmlns="http://www.w3.org/2000/svg"
        width={size}
        height={size}
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={sw}
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden={labelled ? undefined : true}
        focusable="false"
        className={className}
        style={color ? { color, ...style } : style}
        {...rest}
      >
        {body}
      </svg>
    );
  }
  Icon.displayName = name;
  return Icon;
}

// ── Navigation ────────────────────────────────────────────────────────────────
/** Overview: one tall tile beside two short ones. */
export const LayoutDashboard = make(
  "LayoutDashboard",
  <>
    <rect x="3.5" y="3.5" width="7" height="17" rx="2" />
    <rect x="13.5" y="3.5" width="7" height="7" rx="2" />
    <rect x="13.5" y="13.5" width="7" height="7" rx="2" />
  </>,
);

/** Assistant: a soft four-point spark with a small companion. */
export const Sparkles = make(
  "Sparkles",
  <>
    <path d="M11 3.5c.5 4.3 2.4 6.2 6.7 6.7-4.3.5-6.2 2.4-6.7 6.7-.5-4.3-2.4-6.2-6.7-6.7 4.3-.5 6.2-2.4 6.7-6.7z" />
    <path d="M18 16.5v4M16 18.5h4" />
  </>,
);

/** Purchase order: a page with a folded corner and two lines. */
export const FileSpreadsheet = make(
  "FileSpreadsheet",
  <>
    <path d="M13.5 3.5H7a1.5 1.5 0 0 0-1.5 1.5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5z" />
    <path d="M13.5 3.5v5h5" />
    <path d="M9 13h6M9 16.5h3.5" />
  </>,
);

/** Tasks: two ticked rows. */
export const ListChecks = make(
  "ListChecks",
  <>
    <path d="M4 7.2 5.8 9 9 5.6" />
    <path d="M12.5 7.5h7.5" />
    <path d="M4 15.7 5.8 17.5 9 14.1" />
    <path d="M12.5 16h7.5" />
  </>,
);

/** Conversations: one bubble answering another. */
export const MessagesSquare = make(
  "MessagesSquare",
  <>
    <path d="M4 6a2 2 0 0 1 2-2h7.5a2 2 0 0 1 2 2v4.5a2 2 0 0 1-2 2H9l-3.5 3v-3H6a2 2 0 0 1-2-2z" />
    <path d="M15.5 8.5H18a2 2 0 0 1 2 2V15a2 2 0 0 1-2 2h-.5v3L14 17h-3.5a2 2 0 0 1-2-2v-.5" />
  </>,
);

/** Raise an issue: a pennant. */
export const Flag = make(
  "Flag",
  <>
    <path d="M5.5 20.5v-16" />
    <path d="M5.5 5h11.5l-2.4 3.75L17 12.5H5.5" />
  </>,
);

/** Shipments: a box truck on two wheels. */
export const Truck = make(
  "Truck",
  <>
    <path d="M3.5 16.5V7a1 1 0 0 1 1-1h8.5a1 1 0 0 1 1 1v9.5" />
    <path d="M14 9.5h3.3a1 1 0 0 1 .8.4l2.2 2.9a1 1 0 0 1 .2.6v3.1h-1.2" />
    <path d="M9.2 16.5h5.6M3.5 16.5h1.3" />
    <circle cx="7" cy="16.75" r="2" />
    <circle cx="17" cy="16.75" r="2" />
  </>,
);

export const Menu = make("Menu", <path d="M4 8.5h16M4 15.5h10" />);
export const X = make("X", <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />);
export const LogOut = make(
  "LogOut",
  <>
    <path d="M10 4.5H6.5a1.5 1.5 0 0 0-1.5 1.5v12a1.5 1.5 0 0 0 1.5 1.5H10" />
    <path d="M14.5 8l4 4-4 4M18.5 12H9.5" />
  </>,
);

// ── Direction ─────────────────────────────────────────────────────────────────
export const ArrowRight = make("ArrowRight", <path d="M5 12h14M13.5 6.5 19 12l-5.5 5.5" />);
export const ArrowLeft = make("ArrowLeft", <path d="M19 12H5M10.5 6.5 5 12l5.5 5.5" />);
export const ChevronRight = make("ChevronRight", <path d="M9.5 6l6 6-6 6" />);
export const Plus = make("Plus", <path d="M12 5v14M5 12h14" />);

// ── Status ────────────────────────────────────────────────────────────────────
export const CheckCircle2 = make(
  "CheckCircle2",
  <>
    <circle cx="12" cy="12" r="8.5" />
    <path d="m8.6 12.3 2.3 2.2 4.5-4.8" />
  </>,
);
export const AlertCircle = make(
  "AlertCircle",
  <>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 8v4.5M12 15.9v.1" />
  </>,
);
export const AlertTriangle = make(
  "AlertTriangle",
  <>
    <path d="M10.3 4.7a2 2 0 0 1 3.4 0l6.8 11.8a2 2 0 0 1-1.7 3H5.2a2 2 0 0 1-1.7-3z" />
    <path d="M12 9.5V13M12 16.2v.1" />
  </>,
);
export const ShieldAlert = make(
  "ShieldAlert",
  <>
    <path d="M12 3.5 18.5 6v5.3c0 4.2-2.7 7.4-6.5 8.9-3.8-1.5-6.5-4.7-6.5-8.9V6z" />
    <path d="M12 8.5V12M12 15.2v.1" />
  </>,
);
export const Clock = make(
  "Clock",
  <>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 7.5V12l3 1.8" />
  </>,
);
export const Lock = make(
  "Lock",
  <>
    <rect x="5" y="10.5" width="14" height="10" rx="2" />
    <path d="M8.5 10.5V7.5a3.5 3.5 0 0 1 7 0v3" />
  </>,
);
export const ThumbsUp = make(
  "ThumbsUp",
  <>
    <path d="M8.5 10.5 11.6 4.3a1.7 1.7 0 0 1 3.2 1L14.3 9.5h4.4a1.8 1.8 0 0 1 1.8 2.1l-1.1 6.4a2 2 0 0 1-2 1.7H8.5z" />
    <path d="M4.5 10.5h4V20h-4z" />
  </>,
);
/** Spinner: an open arc (spins with animate-spin). */
export const Loader2 = make("Loader2", <path d="M20.5 12a8.5 8.5 0 1 1-8.5-8.5" />);

// ── Dates and history ─────────────────────────────────────────────────────────
export const CalendarCheck = make(
  "CalendarCheck",
  <>
    <rect x="3.5" y="5" width="17" height="15.5" rx="2" />
    <path d="M3.5 9.5h17M8 3v4M16 3v4" />
    <path d="m9 15 2 2 4-4" />
  </>,
);
export const History = make(
  "History",
  <>
    <path d="M4.2 13a8 8 0 1 0 1.9-6.6L4 8.5" />
    <path d="M4 4.5v4h4" />
    <path d="M12 8v4l2.7 1.6" />
  </>,
);

// ── Actions ───────────────────────────────────────────────────────────────────
export const Save = make(
  "Save",
  <>
    <path d="M5 4h11.2L20 7.8V19a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z" />
    <path d="M8 20v-5.5h8V20M8 4v3.5h6" />
  </>,
);
export const Send = make(
  "Send",
  <>
    <path d="M20.5 3.5 10.2 13.8" />
    <path d="M20.5 3.5 14 20.5l-3.8-6.7L3.5 10z" />
  </>,
);
export const SendHorizonal = make(
  "SendHorizonal",
  <>
    <path d="M4.5 4.5 20 12 4.5 19.5 7 12z" />
    <path d="M7 12h6" />
  </>,
);
export const RefreshCcw = make(
  "RefreshCcw",
  <>
    <path d="M19.5 10.5A7.7 7.7 0 0 0 5.7 7L4 8.7" />
    <path d="M4 4.5v4.2h4.2" />
    <path d="M4.5 13.5A7.7 7.7 0 0 0 18.3 17l1.7-1.7" />
    <path d="M20 19.5v-4.2h-4.2" />
  </>,
);
export const Search = make(
  "Search",
  <>
    <circle cx="11" cy="11" r="6.5" />
    <path d="m20 20-4.4-4.4" />
  </>,
);
export const Wrench = make(
  "Wrench",
  <path d="M14.8 4.2a5 5 0 0 0-5.3 7.1L4.6 16.2a2.1 2.1 0 0 0 3 3l4.9-4.9a5 5 0 0 0 7.1-5.3l-3 3-2.9-.7-.7-2.9z" />,
);

// ── Mail and goods ────────────────────────────────────────────────────────────
export const Mail = make(
  "Mail",
  <>
    <rect x="3.5" y="5.5" width="17" height="13" rx="2" />
    <path d="m4.5 7.5 7.5 5.5 7.5-5.5" />
  </>,
);
/** Calls: a handset. */
export const Phone = make(
  "Phone",
  <path d="M6.6 3.8h2.6l1.4 3.9-1.9 1.3a10.6 10.6 0 0 0 6.3 6.3l1.3-1.9 3.9 1.4v2.6a1.8 1.8 0 0 1-1.9 1.8A15.9 15.9 0 0 1 4.8 5.7a1.8 1.8 0 0 1 1.8-1.9Z" />,
);
/** Incoming call: handset with an arrow pointing in. */
export const PhoneIncoming = make(
  "PhoneIncoming",
  <>
    <path d="M6.6 3.8h2.6l1.4 3.9-1.9 1.3a10.6 10.6 0 0 0 6.3 6.3l1.3-1.9 3.9 1.4v2.6a1.8 1.8 0 0 1-1.9 1.8A15.9 15.9 0 0 1 4.8 5.7a1.8 1.8 0 0 1 1.8-1.9Z" />
    <path d="M20 4l-5 5M15 5v4h4" />
  </>,
);
/** Outgoing call: handset with an arrow pointing out. */
export const PhoneOutgoing = make(
  "PhoneOutgoing",
  <>
    <path d="M6.6 3.8h2.6l1.4 3.9-1.9 1.3a10.6 10.6 0 0 0 6.3 6.3l1.3-1.9 3.9 1.4v2.6a1.8 1.8 0 0 1-1.9 1.8A15.9 15.9 0 0 1 4.8 5.7a1.8 1.8 0 0 1 1.8-1.9Z" />
    <path d="M15 9l5-5M16 4h4v4" />
  </>,
);
export const Inbox = make(
  "Inbox",
  <>
    <path d="M3.5 13.5 6 6.4A1.5 1.5 0 0 1 7.4 5.4h9.2A1.5 1.5 0 0 1 18 6.4l2.5 7.1V18a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 18z" />
    <path d="M3.5 13.5H8l1.3 2.2h5.4l1.3-2.2h4.5" />
  </>,
);
export const Package = make(
  "Package",
  <>
    <path d="M12 3.5 19.5 7.6v8.8L12 20.5l-7.5-4.1V7.6z" />
    <path d="M4.5 7.6 12 11.7l7.5-4.1M12 11.7v8.8" />
  </>,
);

// ── People ────────────────────────────────────────────────────────────────────
export const MessageSquare = make(
  "MessageSquare",
  <path d="M5.5 5h13a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H10l-4.5 3.5V17a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z" />,
);
export const User = make(
  "User",
  <>
    <circle cx="12" cy="8.5" r="3.5" />
    <path d="M5 20a7 7 0 0 1 14 0" />
  </>,
);
export const Bot = make(
  "Bot",
  <>
    <rect x="4.5" y="8" width="15" height="11.5" rx="3" />
    <path d="M12 8V4.5M9.5 13v1.5M14.5 13v1.5" />
  </>,
);

// ── Shipments and task workspace ──────────────────────────────────────────────
/** All orders: two stacked sheets. */
export const Layers = make(
  "Layers",
  <>
    <path d="M12 4 20 8.2 12 12.4 4 8.2z" />
    <path d="m4 12.4 8 4.2 8-4.2" />
    <path d="m4 16.2 8 4.2 8-4.2" />
  </>,
);
/** Hub / customs: a shed with a roller door. */
export const Warehouse = make(
  "Warehouse",
  <>
    <path d="M3.5 20.5V9.2L12 4.5l8.5 4.7v11.3" />
    <path d="M7.5 20.5v-8h9v8M7.5 15.5h9" />
  </>,
);
export const RefreshCw = make(
  "RefreshCw",
  <>
    <path d="M4.5 12a7.5 7.5 0 0 1 13-5.1L19.5 9" />
    <path d="M19.5 4.5V9H15" />
    <path d="M19.5 12a7.5 7.5 0 0 1-13 5.1L4.5 15" />
    <path d="M4.5 19.5V15H9" />
  </>,
);
/** Priority: a single clean flame. */
export const Flame = make(
  "Flame",
  <path d="M12 20.5c-3.3 0-6-2.4-6-5.7 0-3.6 3-5.4 3.6-9.3 2.5 1.4 3.7 3.7 3.4 6 1-.4 1.8-1.4 2.1-2.6 1.8 1.5 2.9 3.6 2.9 5.9 0 3.3-2.7 5.7-6 5.7z" />,
);
export const Link2 = make(
  "Link2",
  <>
    <path d="M10 8H8a4 4 0 0 0 0 8h2M14 8h2a4 4 0 0 1 0 8h-2" />
    <path d="M9 12h6" />
  </>,
);
export const ArrowUpCircle = make(
  "ArrowUpCircle",
  <>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 16V8.5M8.8 11.5 12 8.3l3.2 3.2" />
  </>,
);
export const Paperclip = make(
  "Paperclip",
  <path d="m19 11.5-6.8 6.8a4.2 4.2 0 0 1-6-6l7.1-7.1a2.8 2.8 0 0 1 4 4l-7 7a1.4 1.4 0 0 1-2-2l6.4-6.4" />,
);
export const PanelRightClose = make(
  "PanelRightClose",
  <>
    <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
    <path d="M15 4.5v15M9 9.5l2.5 2.5L9 14.5" />
  </>,
);
export const PanelRightOpen = make(
  "PanelRightOpen",
  <>
    <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
    <path d="M15 4.5v15M11 9.5 8.5 12l2.5 2.5" />
  </>,
);

// ── Top bar, files and board ──────────────────────────────────────────────────
export const Bell = make(
  "Bell",
  <>
    <path d="M6.5 16.5V11a5.5 5.5 0 0 1 11 0v5.5l1.5 1.5H5z" />
    <path d="M10 20.5h4" />
  </>,
);
export const CheckCheck = make("CheckCheck", <path d="m3.5 12.5 3.5 3.5 7-7.5M12 15.5l.5.5 8-8.5" />);
export const Sun = make(
  "Sun",
  <>
    <circle cx="12" cy="12" r="3.75" />
    <path d="M12 3.5v1.5M12 19v1.5M3.5 12H5M19 12h1.5M6 6l1 1M17 17l1 1M6 18l1-1M17 7l1-1" />
  </>,
);
export const Moon = make("Moon", <path d="M19.5 14.2A7.8 7.8 0 0 1 9.8 4.5a7.8 7.8 0 1 0 9.7 9.7z" />);
export const ArrowUp = make("ArrowUp", <path d="M12 19V5M6.5 10.5 12 5l5.5 5.5" />);
export const ArrowDown = make("ArrowDown", <path d="M12 5v14M6.5 13.5 12 19l5.5-5.5" />);
export const Download = make(
  "Download",
  <>
    <path d="M12 4v11M7.5 10.5 12 15l4.5-4.5" />
    <path d="M4.5 16v2.5a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5V16" />
  </>,
);
export const Eye = make(
  "Eye",
  <>
    <path d="M2.8 12C4.8 8 8.1 6 12 6s7.2 2 9.2 6c-2 4-5.3 6-9.2 6s-7.2-2-9.2-6z" />
    <circle cx="12" cy="12" r="2.75" />
  </>,
);
export const EyeOff = make(
  "EyeOff",
  <>
    <path d="M9.8 6.3A9.3 9.3 0 0 1 12 6c3.9 0 7.2 2 9.2 6a12 12 0 0 1-2.3 3.1M6.3 7.8A11.4 11.4 0 0 0 2.8 12c2 4 5.3 6 9.2 6a9 9 0 0 0 4.4-1.1" />
    <path d="M10 10a2.75 2.75 0 0 0 3.9 3.9M4 4l16 16" />
  </>,
);
export const FileText = make(
  "FileText",
  <>
    <path d="M13.5 3.5H7a1.5 1.5 0 0 0-1.5 1.5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5z" />
    <path d="M13.5 3.5v5h5M9 12.5h6M9 16h6" />
  </>,
);
export const FileDown = make(
  "FileDown",
  <>
    <path d="M13.5 3.5H7a1.5 1.5 0 0 0-1.5 1.5v14A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V8.5z" />
    <path d="M13.5 3.5v5h5M12 11.5v5.5M9.5 14.5 12 17l2.5-2.5" />
  </>,
);
export const Settings2 = make(
  "Settings2",
  <>
    <path d="M4 7.5h9M17 7.5h3M4 16.5h3M11 16.5h9" />
    <circle cx="15" cy="7.5" r="2" />
    <circle cx="9" cy="16.5" r="2" />
  </>,
);
export const Trash2 = make(
  "Trash2",
  <>
    <path d="M4.5 7h15M9.5 7V5a1 1 0 0 1 1-1h3a1 1 0 0 1 1 1v2" />
    <path d="M6.5 7l.8 12a1.5 1.5 0 0 0 1.5 1.5h6.4a1.5 1.5 0 0 0 1.5-1.5l.8-12M10 11v5.5M14 11v5.5" />
  </>,
);

// ── Staff app and Employee Portal ─────────────────────────────────────────────
export const Check = make("Check", <path d="m5 12.5 4.5 4.5L19 7.5" />);
export const ChevronDown = make("ChevronDown", <path d="m6 9.5 6 6 6-6" />);
export const ChevronLeft = make("ChevronLeft", <path d="M14.5 6l-6 6 6 6" />);
export const ArrowUpRight = make("ArrowUpRight", <path d="M7 17 17 7M9 7h8v8" />);
export const ArrowDownLeft = make("ArrowDownLeft", <path d="M17 7 7 17M15 17H7V9" />);
export const ArrowUpDown = make("ArrowUpDown", <path d="M8 19V5M4.5 8.5 8 5l3.5 3.5M16 5v14M12.5 15.5 16 19l3.5-3.5" />);
export const CornerDownRight = make("CornerDownRight", <path d="M5 4.5V11a3 3 0 0 0 3 3h11M15 10l4 4-4 4" />);
export const ExternalLink = make(
  "ExternalLink",
  <>
    <path d="M13.5 4.5h6v6M19.5 4.5 11 13" />
    <path d="M17.5 14v4a1.5 1.5 0 0 1-1.5 1.5H6A1.5 1.5 0 0 1 4.5 18V8A1.5 1.5 0 0 1 6 6.5h4" />
  </>,
);
export const MoreHorizontal = make("MoreHorizontal", <path d="M6 12h.01M12 12h.01M18 12h.01" />);
export const Info = make(
  "Info",
  <>
    <circle cx="12" cy="12" r="8.5" />
    <path d="M12 11v5M12 8.1v.1" />
  </>,
);
export const TriangleAlert = AlertTriangle;
export const Ban = make(
  "Ban",
  <>
    <circle cx="12" cy="12" r="8.5" />
    <path d="m6 6 12 12" />
  </>,
);
export const Activity = make("Activity", <path d="M3.5 12h3.5l2.5-6.5 5 13 2.5-6.5h3.5" />);
export const BarChart3 = make("BarChart3", <path d="M4.5 4.5v15h15M9 16v-4M13.5 16V8M18 16v-6" />);
export const PieChart = make(
  "PieChart",
  <>
    <path d="M12 3.5v8.5h8.5A8.5 8.5 0 0 0 12 3.5z" />
    <path d="M9 4.1A8.5 8.5 0 1 0 19.9 15" />
  </>,
);
export const Gauge = make(
  "Gauge",
  <>
    <path d="M4.2 16.5a8.5 8.5 0 1 1 15.6 0" />
    <path d="m12 13 3.5-4" />
    <circle cx="12" cy="13.5" r="1" />
  </>,
);
export const Building2 = make(
  "Building2",
  <>
    <path d="M5 20.5V5a1.5 1.5 0 0 1 1.5-1.5h7A1.5 1.5 0 0 1 15 5v15.5M15 9.5h3a1.5 1.5 0 0 1 1.5 1.5v9.5M3.5 20.5h17" />
    <path d="M8.5 7.5h3M8.5 11h3M8.5 14.5h3" />
  </>,
);
export const Factory = make(
  "Factory",
  <>
    <path d="M3.5 20.5V10l5 3V10l5 3V10l5 3V4.5h2v16z" />
    <path d="M3.5 20.5h17M8 17h1M12.5 17h1" />
  </>,
);
export const Calendar = make(
  "Calendar",
  <>
    <rect x="3.5" y="5" width="17" height="15.5" rx="2" />
    <path d="M3.5 9.5h17M8 3v4M16 3v4" />
  </>,
);
export const CalendarClock = make(
  "CalendarClock",
  <>
    <path d="M20.5 10.5v-3.5a2 2 0 0 0-2-2h-13a2 2 0 0 0-2 2v11.5a2 2 0 0 0 2 2h5" />
    <path d="M3.5 9.5h17M8 3v4M16 3v4" />
    <circle cx="16.5" cy="16.5" r="4" />
    <path d="M16.5 14.8v1.9l1.2.8" />
  </>,
);
export const CheckSquare = make(
  "CheckSquare",
  <>
    <rect x="4" y="4" width="16" height="16" rx="2.5" />
    <path d="m8.5 12.2 2.4 2.3 4.6-5" />
  </>,
);
export const ClipboardCheck = make(
  "ClipboardCheck",
  <>
    <path d="M9 5H7a1.5 1.5 0 0 0-1.5 1.5v12.5A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V6.5A1.5 1.5 0 0 0 17 5h-2" />
    <rect x="9" y="3.5" width="6" height="3" rx="1" />
    <path d="m9 13.5 2 2 4-4" />
  </>,
);
export const ClipboardList = make(
  "ClipboardList",
  <>
    <path d="M9 5H7a1.5 1.5 0 0 0-1.5 1.5v12.5A1.5 1.5 0 0 0 7 20.5h10a1.5 1.5 0 0 0 1.5-1.5V6.5A1.5 1.5 0 0 0 17 5h-2" />
    <rect x="9" y="3.5" width="6" height="3" rx="1" />
    <path d="M9 11h6M9 14.5h6M9 18h3.5" />
  </>,
);
export const Columns3 = make(
  "Columns3",
  <>
    <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
    <path d="M9.2 4.5v15M14.8 4.5v15" />
  </>,
);
export const Copy = make(
  "Copy",
  <>
    <rect x="8.5" y="8.5" width="11" height="11" rx="2" />
    <path d="M15.5 8.5V6a1.5 1.5 0 0 0-1.5-1.5H6A1.5 1.5 0 0 0 4.5 6v8A1.5 1.5 0 0 0 6 15.5h2.5" />
  </>,
);
export const Database = make(
  "Database",
  <>
    <ellipse cx="12" cy="6" rx="7.5" ry="2.5" />
    <path d="M4.5 6v12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5V6" />
    <path d="M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5" />
  </>,
);
export const Pencil = make(
  "Pencil",
  <>
    <path d="M15.5 4.8a2 2 0 0 1 2.8 0l.9.9a2 2 0 0 1 0 2.8L8.5 19.2l-4 1 1-4z" />
    <path d="m14 6.5 3.5 3.5" />
  </>,
);
export const Edit3 = make(
  "Edit3",
  <>
    <path d="M12 20h8" />
    <path d="M15.5 4.8a2 2 0 0 1 2.8 2.8L8 17.9l-3.5.8.8-3.5z" />
  </>,
);
export const Settings = make(
  "Settings",
  <>
    <circle cx="12" cy="12" r="3" />
    <path d="M12 3.5v2M12 18.5v2M20.5 12h-2M5.5 12h-2M18 6l-1.4 1.4M7.4 16.6 6 18M18 18l-1.4-1.4M7.4 7.4 6 6" />
  </>,
);
export const SlidersHorizontal = make(
  "SlidersHorizontal",
  <>
    <path d="M4 6.5h9M17 6.5h3M4 12h3M11 12h9M4 17.5h11M19 17.5h1" />
    <circle cx="15" cy="6.5" r="2" />
    <circle cx="9" cy="12" r="2" />
    <circle cx="17" cy="17.5" r="2" />
  </>,
);
export const ListFilter = make("ListFilter", <path d="M4 7h16M7 12h10M10 17h4" />);
export const Maximize2 = make("Maximize2", <path d="M14 4.5h5.5V10M19.5 4.5 13.5 10.5M10 19.5H4.5V14M4.5 19.5l6-6" />);
export const Minimize2 = make("Minimize2", <path d="M19.5 4.5 14 10M14 5.5V10h4.5M4.5 19.5 10 14M10 18.5V14H5.5" />);
export const KeyRound = make(
  "KeyRound",
  <>
    <circle cx="8" cy="15.5" r="4" />
    <path d="m11 12.5 8.5-8.5M16 7.5l2.5 2.5M14 9.5l1.5 1.5" />
  </>,
);
export const MailCheck = make(
  "MailCheck",
  <>
    <path d="M20.5 12.5V7.5a2 2 0 0 0-2-2h-13a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h7" />
    <path d="m4.5 7.5 7.5 5.5 7.5-5.5M15 18l2 2 4-4" />
  </>,
);
export const PackageCheck = make(
  "PackageCheck",
  <>
    <path d="M20 11V7.6L12.5 3.5 5 7.6v8.8l7.5 4.1" />
    <path d="m5 7.6 7.5 4.1L20 7.6M12.5 11.7v8.8" />
    <path d="m15.5 18 1.8 1.8 3.2-3.3" />
  </>,
);
export const PackageSearch = make(
  "PackageSearch",
  <>
    <path d="M20 10.5V7.6L12.5 3.5 5 7.6v8.8l7.5 4.1" />
    <path d="m5 7.6 7.5 4.1L20 7.6M12.5 11.7v8.8" />
    <circle cx="18" cy="17" r="2.25" />
    <path d="m19.6 18.6 1.4 1.4" />
  </>,
);
export const Pause = make("Pause", <path d="M9 5.5v13M15 5.5v13" />);
export const Power = make(
  "Power",
  <>
    <path d="M12 3.5v8" />
    <path d="M7.3 6.5a7.5 7.5 0 1 0 9.4 0" />
  </>,
);
export const RotateCcw = make(
  "RotateCcw",
  <>
    <path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3L4.5 9" />
    <path d="M4.5 4.5V9H9" />
  </>,
);
export const Scale = make(
  "Scale",
  <>
    <path d="M12 4v16.5M8 20.5h8M5 7.5h14" />
    <path d="m5 7.5-2.5 6a3 3 0 0 0 5 0zM19 7.5l-2.5 6a3 3 0 0 0 5 0z" />
  </>,
);
export const ScrollText = make(
  "ScrollText",
  <>
    <path d="M7.5 20.5h10a2 2 0 0 0 2-2V16h-10v2.5a2 2 0 0 1-4 0V5.5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2V16" />
    <path d="M9.5 8h5M9.5 11.5h5" />
  </>,
);
export const ShieldCheck = make(
  "ShieldCheck",
  <>
    <path d="M12 3.5 18.5 6v5.3c0 4.2-2.7 7.4-6.5 8.9-3.8-1.5-6.5-4.7-6.5-8.9V6z" />
    <path d="m9.2 12 2 2 3.8-4" />
  </>,
);
export const ThumbsDown = make(
  "ThumbsDown",
  <>
    <path d="M15.5 13.5 12.4 19.7a1.7 1.7 0 0 1-3.2-1l.5-4.2H5.3a1.8 1.8 0 0 1-1.8-2.1l1.1-6.4a2 2 0 0 1 2-1.7h8.9z" />
    <path d="M19.5 13.5h-4V4h4z" />
  </>,
);
export const Trophy = make(
  "Trophy",
  <>
    <path d="M7.5 4h9v5a4.5 4.5 0 0 1-9 0z" />
    <path d="M7.5 6H4.5v1.5A3 3 0 0 0 7.6 10.5M16.5 6h3v1.5a3 3 0 0 1-3.1 3" />
    <path d="M12 13.5V17M8.5 20.5h7M9.5 20.5c0-2 1-3.5 2.5-3.5s2.5 1.5 2.5 3.5" />
  </>,
);
export const Upload = make(
  "Upload",
  <>
    <path d="M12 15V4M7.5 8.5 12 4l4.5 4.5" />
    <path d="M4.5 16v2.5a1.5 1.5 0 0 0 1.5 1.5h12a1.5 1.5 0 0 0 1.5-1.5V16" />
  </>,
);
export const UserRound = User;
export const UserCheck = make(
  "UserCheck",
  <>
    <circle cx="10" cy="8.5" r="3.5" />
    <path d="M3.5 20a6.5 6.5 0 0 1 11-4.7M15.5 18.5l2 2 3.5-3.7" />
  </>,
);
export const UserPlus = make(
  "UserPlus",
  <>
    <circle cx="10" cy="8.5" r="3.5" />
    <path d="M3.5 20a6.5 6.5 0 0 1 12.2-3.1M18.5 14v6M15.5 17h6" />
  </>,
);
export const UserCog = make(
  "UserCog",
  <>
    <circle cx="10" cy="8.5" r="3.5" />
    <path d="M3.5 20a6.5 6.5 0 0 1 9.5-5.8" />
    <circle cx="17.5" cy="17.5" r="2" />
    <path d="M17.5 13.5v2M17.5 19.5v2M21.5 17.5h-2M15.5 17.5h-2" />
  </>,
);
export const Users = make(
  "Users",
  <>
    <circle cx="9" cy="8.5" r="3.25" />
    <path d="M3 19.5a6 6 0 0 1 12 0" />
    <path d="M15 5.4a3.25 3.25 0 0 1 0 6.2M17.5 14a6 6 0 0 1 3.5 5.5" />
  </>,
);
export const Wand2 = make(
  "Wand2",
  <>
    <path d="m4 20 11-11M13.5 7.5l3 3" />
    <path d="M18 3.5v3M16.5 5h3M20 10v2M19 11h2M10 3.5v2M9 4.5h2" />
  </>,
);

/** lucide-compatible type for icon props in nav item lists and the like. */
export type LucideIcon = ReturnType<typeof make>;
export const Star = make(
  "Star",
  <path d="m12 3.8 2.5 5.1 5.6.8-4 3.9 1 5.6-5.1-2.7-5 2.7.9-5.6-4-3.9 5.6-.8L12 3.8Z" />,
);
export const Pin = make(
  "Pin",
  <>
    <path d="M9 4.5h6M10 4.5v5.2L7 13.5h10l-3-3.8V4.5" />
    <path d="M12 13.5v6" />
  </>,
);

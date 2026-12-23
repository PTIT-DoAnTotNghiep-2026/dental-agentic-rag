// Icon vẽ tay: lưới 20 px, nét 1.5 px, đầu nét tròn, màu theo currentColor. Logo dùng dải màu
// trời -> tím (accent -> iris) của bảng màu.
import { useId, type SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };

function Icon({ size = 20, children, ...rest }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.5}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
      {...rest}
    >
      {children}
    </svg>
  );
}

/** Thân răng hai chân trên lưới 20 px (x 3–17, y 3.2–16.8). */
const TOOTH_PATH =
  "M6.2 3.2c-1.9 0-3.2 1.5-3.2 3.6 0 2 .8 3.3 1.3 4.9.5 1.6.6 5.1 2.1 5.1 1.2 0 1.2-3.3 2.2-4.3.4-.4.9-.4 1.4 0 1 1 1 4.3 2.2 4.3 1.5 0 1.6-3.5 2.1-5.1.5-1.6 1.3-2.9 1.3-4.9 0-2.1-1.3-3.6-3.2-3.6-1.4 0-2.1.8-3.1.8s-1.7-.8-3.1-.8Z";

/** Logo: bong bóng hội thoại chuyển sắc trời -> tím, thân răng trắng, tia sáng nhỏ ở góc trên. */
export function BrandMark({ size = 32, title }: { size?: number; title?: string }) {
  const id = useId();
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 40 40"
      role={title ? "img" : undefined}
      aria-hidden={title ? undefined : true}
      aria-label={title}
    >
      <defs>
        <linearGradient id={`${id}-g`} x1="4" y1="4" x2="36" y2="34" gradientUnits="userSpaceOnUse">
          <stop offset="0" stopColor="rgb(var(--accent))" />
          <stop offset="1" stopColor="rgb(var(--iris))" />
        </linearGradient>
        <linearGradient id={`${id}-s`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff" stopOpacity="0.35" />
          <stop offset="0.6" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      <path
        d="M10.5 3.5h19a7.5 7.5 0 0 1 7.5 7.5v11.5a7.5 7.5 0 0 1-7.5 7.5H15.8l-7.4 6.2c-.7.6-1.7 0-1.5-.9l1.1-5.6A7.5 7.5 0 0 1 3 22.5V11a7.5 7.5 0 0 1 7.5-7.5Z"
        fill={`url(#${id}-g)`}
      />
      <path
        d="M10.5 3.5h19a7.5 7.5 0 0 1 7.5 7.5v11.5a7.5 7.5 0 0 1-7.5 7.5H15.8l-7.4 6.2c-.7.6-1.7 0-1.5-.9l1.1-5.6A7.5 7.5 0 0 1 3 22.5V11a7.5 7.5 0 0 1 7.5-7.5Z"
        fill={`url(#${id}-s)`}
      />
      <path d={TOOTH_PATH} transform="translate(9.6 6.3) scale(1.04)" fill="#fff" stroke="#fff" strokeWidth={0.5} />
      <path d="M31 6.2v3.6M29.2 8h3.6" stroke="#fff" strokeWidth={1.3} strokeLinecap="round" opacity={0.9} />
    </svg>
  );
}

export function PlusIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M10 4.5v11M4.5 10h11" />
    </Icon>
  );
}

/** Mũi tên gửi: đi lên, thân ngắn, đầu nhọn. */
export function SendIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M10 15.5V5" />
      <path d="M5.5 9.2 10 4.5l4.5 4.7" />
    </Icon>
  );
}

export function TrashIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M4 6h12M8.2 6V4.6c0-.4.3-.7.7-.7h2.2c.4 0 .7.3.7.7V6" />
      <path d="M5.6 6l.7 9.3c.1.8.7 1.3 1.4 1.3h4.6c.7 0 1.3-.5 1.4-1.3l.7-9.3" />
    </Icon>
  );
}

export function ExitIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M8 4H5.2c-.7 0-1.2.5-1.2 1.2v9.6c0 .7.5 1.2 1.2 1.2H8" />
      <path d="M11.5 6.5 15 10l-3.5 3.5M15 10H8" />
    </Icon>
  );
}

export function MenuIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M3.5 6h13M3.5 10h13M3.5 14h8" />
    </Icon>
  );
}

export function CloseIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="m5.5 5.5 9 9M14.5 5.5l-9 9" />
    </Icon>
  );
}

export function ChevronIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="m7.5 5 5 5-5 5" />
    </Icon>
  );
}

export function BackIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M15.5 10h-11M9 5.5 4.5 10 9 14.5" />
    </Icon>
  );
}

/** Tam giác cảnh báo bo góc. */
export function AlertIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M8.7 3.8c.6-1 2-1 2.6 0l5.8 10.1c.6 1-.1 2.3-1.3 2.3H4.2c-1.2 0-1.9-1.3-1.3-2.3l5.8-10.1Z" />
      <path d="M10 8v3.2" />
      <circle cx="10" cy="13.8" r=".4" fill="currentColor" />
    </Icon>
  );
}

/** Bảng điều khiển quản trị: khung và ba cột đo. */
export function PanelIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <rect x="3.5" y="3.5" width="13" height="13" rx="2" />
      <path d="M7.5 13v-3M10 13V7M12.5 13v-4.5" />
    </Icon>
  );
}

export function SearchIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <circle cx="9" cy="9" r="5" />
      <path d="m12.8 12.8 3.7 3.7" />
    </Icon>
  );
}

/** Bong bóng hội thoại. */
export function ChatIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M6 4h8a3 3 0 0 1 3 3v4.5a3 3 0 0 1-3 3H9l-3.2 2.4c-.4.3-.9 0-.8-.5l.4-2A3 3 0 0 1 3 11.5V7a3 3 0 0 1 3-3Z" />
    </Icon>
  );
}

/** Đồng hồ có mũi tên quay ngược: lịch sử. */
export function HistoryIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M4 10a6 6 0 1 0 1.8-4.3" />
      <path d="M3.6 3.8v2.6h2.6" />
      <path d="M10 7v3.2l2 1.3" />
    </Icon>
  );
}

export function UsersIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <circle cx="8" cy="7" r="2.6" />
      <path d="M3.5 15.5c.4-2.4 2.2-3.8 4.5-3.8s4.1 1.4 4.5 3.8" />
      <path d="M12.6 4.7a2.4 2.4 0 0 1 0 4.6M14.2 11.9c1.2.5 2 1.6 2.3 3.1" />
    </Icon>
  );
}

/** Khung có cột trái và mũi tên: thu gọn / mở rộng thanh bên. */
export function SidebarIcon({ collapsed, ...props }: IconProps & { collapsed?: boolean }) {
  return (
    <Icon {...props}>
      <rect x="3" y="4" width="14" height="12" rx="2.5" />
      <path d="M7.5 4v12" />
      <path d={collapsed ? "m11 8.2 1.8 1.8-1.8 1.8" : "m13 8.2-1.8 1.8 1.8 1.8"} />
    </Icon>
  );
}

export function EyeIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M2.5 10s2.7-5 7.5-5 7.5 5 7.5 5-2.7 5-7.5 5-7.5-5-7.5-5Z" />
      <circle cx="10" cy="10" r="2.2" />
    </Icon>
  );
}

export function EyeOffIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M3 8.2c1.3 1.6 3.7 3.3 7 3.3s5.7-1.7 7-3.3" />
      <path d="m5.2 10.4-1.4 1.8M8.3 11.4l-.6 2.1M11.7 11.4l.6 2.1M14.8 10.4l1.4 1.8" />
    </Icon>
  );
}

export function BookIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M4 4.5h4.5A2.5 2.5 0 0 1 11 7v9.5a2 2 0 0 0-2-2H4V4.5Z" />
      <path d="M16 4.5h-3.5A2.5 2.5 0 0 0 10 7v9.5a2 2 0 0 1 2-2H16V4.5Z" />
    </Icon>
  );
}

export function DatabaseIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <ellipse cx="10" cy="5.5" rx="5.5" ry="2.2" />
      <path d="M4.5 5.5v9c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2v-9" />
      <path d="M4.5 10c0 1.2 2.5 2.2 5.5 2.2s5.5-1 5.5-2.2" />
    </Icon>
  );
}

export function ThumbUpIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M6.5 9.5v6H4a1 1 0 0 1-1-1v-4a1 1 0 0 1 1-1h2.5Z" />
      <path d="M6.5 9.5 9.4 4.2a1.2 1.2 0 0 1 2.2.7v2.6h3.3a1.5 1.5 0 0 1 1.5 1.8l-.8 4.4a1.8 1.8 0 0 1-1.8 1.5H6.5" />
    </Icon>
  );
}

export function ThumbDownIcon(props: IconProps) {
  return (
    <Icon {...props}>
      <path d="M6.5 10.5v-6H4a1 1 0 0 0-1 1v4a1 1 0 0 0 1 1h2.5Z" />
      <path d="M6.5 10.5 9.4 15.8a1.2 1.2 0 0 0 2.2-.7v-2.6h3.3a1.5 1.5 0 0 0 1.5-1.8l-.8-4.4a1.8 1.8 0 0 0-1.8-1.5H6.5" />
    </Icon>
  );
}

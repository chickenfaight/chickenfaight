// A player's model as a little chicken (PROTOCOL.md, "Chickens"): a color, a body shape, and a hat.
// Pure SVG with one gentle bob (`chick-bob` in globals.css), which reduced motion stops.
import type { Chicken as Look } from "../lib/protocol";
export { robotChicken } from "../lib/protocol";

// Body and wing fills; `ink` is the eyes, light on the dark "night" chicken.
const COLORS: Record<Look["color"], { body: string; wing: string; ink: string }> = {
  sunny: { body: "#FFD34D", wing: "#F0B429", ink: "#2B2118" },
  snow: { body: "#F7F5F0", wing: "#DCD6C8", ink: "#2B2118" },
  cocoa: { body: "#B98152", wing: "#946039", ink: "#24160C" },
  ember: { body: "#FF8A57", wing: "#E8693A", ink: "#2B160C" },
  mint: { body: "#8BE3BD", wing: "#5DC99D", ink: "#12291F" },
  sky: { body: "#8ECDFF", wing: "#5EAEF0", ink: "#0F2236" },
  lilac: { body: "#CBB2FF", wing: "#A98AF2", ink: "#1F1636" },
  night: { body: "#474B6B", wing: "#353852", ink: "#F4F1FF" },
};
export const CHICKEN_COLOR_LABEL: Record<Look["color"], string> = {
  sunny: "Sunny", snow: "Snow", cocoa: "Cocoa", ember: "Ember", mint: "Mint", sky: "Sky", lilac: "Lilac", night: "Night",
};
export const CHICKEN_COLOR_SWATCH: Record<Look["color"], string> = Object.fromEntries(
  Object.entries(COLORS).map(([color, { body }]) => [color, body]),
) as Record<Look["color"], string>;

// Body radii; every chicken stands on the same ground line.
const SHAPES: Record<Look["shape"], { rx: number; ry: number }> = {
  round: { rx: 19, ry: 18 },
  tall: { rx: 15, ry: 22 },
  chonk: { rx: 24, ry: 17 },
  tiny: { rx: 13, ry: 12 },
};
export const CHICKEN_SHAPE_LABEL: Record<Look["shape"], string> = { round: "Round", tall: "Tall", chonk: "Chonk", tiny: "Tiny" };
export const CHICKEN_HAT_LABEL: Record<Look["hat"], string> = {
  none: "No hat", top: "Top hat", cap: "Cap", crown: "Crown", party: "Party hat", cowboy: "Cowboy hat", beanie: "Beanie", flower: "Flower",
};

const GROUND = 60;
const ORANGE = "#F59E2B";
const COMB = "#EF4B52";

function Hat({ hat, x, top, rx }: { hat: Look["hat"]; x: number; top: number; rx: number }) {
  switch (hat) {
    case "top":
      return <g>
        <rect x={x - 7} y={top - 13} width={14} height={13} rx={1.5} fill="#22222C" />
        <rect x={x - 7} y={top - 5} width={14} height={2.5} fill={COMB} />
        <rect x={x - 11} y={top - 1.5} width={22} height={3} rx={1.5} fill="#22222C" />
      </g>;
    case "cap":
      return <g>
        <path d={`M${x - 9} ${top + 1} a9 8 0 0 1 18 0 z`} fill="#3B82F6" />
        <path d={`M${x + 6} ${top + 1} h9 a2 2 0 0 1 0 3 h-9 z`} fill="#2563EB" />
        <circle cx={x} cy={top - 7} r={1.5} fill="#2563EB" />
      </g>;
    case "crown":
      return <path d={`M${x - 9} ${top + 1} v-9 l4.5 4 l4.5 -7 l4.5 7 l4.5 -4 v9 z`} fill="#FBBF24" stroke="#D97706" strokeWidth={1} strokeLinejoin="round" />;
    case "party":
      return <g>
        <path d={`M${x - 7} ${top + 1} L${x} ${top - 16} L${x + 7} ${top + 1} z`} fill="#EC4899" />
        <path d={`M${x - 4.5} ${top - 5} L${x + 4.5} ${top - 5} M${x - 2.5} ${top - 10} L${x + 2.5} ${top - 10}`} stroke="#FDE047" strokeWidth={2} strokeLinecap="round" />
        <circle cx={x} cy={top - 16} r={2.5} fill="#FDE047" />
      </g>;
    case "cowboy":
      return <g>
        <ellipse cx={x} cy={top} rx={Math.max(15, rx * 0.8)} ry={3} fill="#8B5A2B" />
        <path d={`M${x - 8} ${top} q0 -11 8 -11 q8 0 8 11 z`} fill="#A86B34" />
        <rect x={x - 8} y={top - 3.5} width={16} height={2} fill="#5C3A1A" />
      </g>;
    case "beanie":
      return <g>
        <path d={`M${x - 10} ${top + 2} a10 10 0 0 1 20 0 z`} fill="#10B981" />
        <rect x={x - 11} y={top} width={22} height={4} rx={2} fill="#059669" />
        <circle cx={x} cy={top - 8.5} r={3} fill="#F9FAFB" />
      </g>;
    case "flower": {
      const fx = x + rx * 0.45, fy = top + 3;
      return <g>
        {[0, 72, 144, 216, 288].map((angle) => <circle key={angle} cx={fx + 3.6 * Math.cos((angle * Math.PI) / 180)} cy={fy + 3.6 * Math.sin((angle * Math.PI) / 180)} r={2.6} fill="#F9A8D4" />)}
        <circle cx={fx} cy={fy} r={2.2} fill="#FDE047" />
      </g>;
    }
    default:
      return null;
  }
}

const METAL = "#A7AFBE";
const VISOR = "#1C2030";
const GLOW = "#7CF7E4";

type Props = {
  chicken: Look; size?: number; still?: boolean; label?: string; className?: string;
  // A robot (cloud model) rather than a hen; `peck` replays a quick peck each time it changes.
  robot?: boolean; peck?: number;
};

// Decorative unless `label` is given; next to a name, leave it unlabeled.
export default function Chicken({ chicken, size = 48, still = false, label, className = "", robot = false, peck = 0 }: Props) {
  const color = COLORS[chicken.color] ?? COLORS.sunny;
  const { rx, ry } = SHAPES[chicken.shape] ?? SHAPES.round;
  const cx = 32, cy = GROUND - 4 - ry, top = cy - ry;
  const eyeY = cy - ry * 0.3, eyeDx = Math.min(6, rx * 0.36);
  // Combs show unless a hat covers the top of the head.
  const comb = !robot && (chicken.hat === "none" || chicken.hat === "flower");
  return <svg viewBox="0 0 64 64" width={size} height={size} className={`shrink-0 overflow-visible ${className}`}
    role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
    <ellipse cx={cx} cy={GROUND + 1} rx={rx * 0.8} ry={2} fill="black" opacity={0.18} />
    <g key={peck} className={peck ? "chick-peck" : undefined}><g className={still ? undefined : "chick-bob"}>
      <path d={`M${cx - 5} ${GROUND - 5} v4 m0 0 h-3 m3 0 h3 M${cx + 5} ${GROUND - 5} v4 m0 0 h-3 m3 0 h3`} stroke={robot ? METAL : ORANGE} strokeWidth={1.8} strokeLinecap="round" fill="none" />
      {robot && <g><line x1={cx} y1={top + 1} x2={cx} y2={top - 6} stroke={METAL} strokeWidth={1.6} strokeLinecap="round" /><circle cx={cx} cy={top - 7.5} r={2.4} fill={COMB} /></g>}
      {comb && <g fill={COMB}><circle cx={cx - 3} cy={top + 0.5} r={2.6} /><circle cx={cx} cy={top - 1} r={3} /><circle cx={cx + 3} cy={top + 0.5} r={2.6} /></g>}
      <ellipse cx={cx} cy={cy} rx={rx} ry={ry} fill={color.body} />
      <ellipse cx={cx + rx * 0.55} cy={cy + ry * 0.2} rx={rx * 0.34} ry={ry * 0.3} fill={color.wing} transform={`rotate(-18 ${cx + rx * 0.55} ${cy + ry * 0.2})`} />
      {robot ? <>
        {/* A visor with two glowing eyes, a belly panel, and rivets. */}
        <rect x={cx - eyeDx - 4} y={eyeY - 3.4} width={2 * eyeDx + 8} height={6.8} rx={3.4} fill={VISOR} />
        <g className={still ? undefined : "chick-blink"}>
          <circle cx={cx - eyeDx} cy={eyeY} r={1.7} fill={GLOW} />
          <circle cx={cx + eyeDx} cy={eyeY} r={1.7} fill={GLOW} />
        </g>
        <rect x={cx - 4.5} y={cy + ry * 0.22} width={9} height={5.5} rx={1.4} fill={color.wing} />
        <circle cx={cx - rx * 0.62} cy={cy + ry * 0.05} r={1.1} fill={color.wing} />
        <circle cx={cx - rx * 0.5} cy={cy + ry * 0.5} r={1.1} fill={color.wing} />
        <path d={`M${cx - 2.6} ${eyeY + 4} L${cx + 2.6} ${eyeY + 4} L${cx} ${eyeY + 7} z`} fill={METAL} strokeLinejoin="round" />
      </> : <>
        <g className={still ? undefined : "chick-blink"}>
          <circle cx={cx - eyeDx} cy={eyeY} r={2.1} fill={color.ink} />
          <circle cx={cx + eyeDx} cy={eyeY} r={2.1} fill={color.ink} />
          <circle cx={cx - eyeDx + 0.7} cy={eyeY - 0.8} r={0.7} fill="white" />
          <circle cx={cx + eyeDx + 0.7} cy={eyeY - 0.8} r={0.7} fill="white" />
        </g>
        <circle cx={cx - eyeDx - 3.5} cy={eyeY + 4} r={2.2} fill="#FF8FA3" opacity={0.55} />
        <circle cx={cx + eyeDx + 3.5} cy={eyeY + 4} r={2.2} fill="#FF8FA3" opacity={0.55} />
        <path d={`M${cx - 2.6} ${eyeY + 2.2} L${cx + 2.6} ${eyeY + 2.2} L${cx} ${eyeY + 5.6} z`} fill={ORANGE} strokeLinejoin="round" />
      </>}
      {!robot && <Hat hat={chicken.hat} x={cx} top={top} rx={rx} />}
    </g></g>
  </svg>;
}

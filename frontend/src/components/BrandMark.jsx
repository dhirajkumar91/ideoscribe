// Ideoscribe logo: a slanted pen nib with two sparks at its tip.
// Shapes are traced from the 1024px source artwork; the viewBox crops to the drawing.
export const BRAND_NAVY = '#2E2A6B'
export const BRAND_AMBER = '#F5A623'
// Nib colour: brand navy in light mode, the near-white text colour in dark mode.
export const BRAND_INK = 'text-[#2E2A6B] dark:text-slate-900'

const NIB_BODY =
  'M584 282L734 407L630 532C584 586 520 622 370 699L358 690C398 566 424 470 474 414Z'
// Hole and slit, cut out of the body with fill-rule evenodd.
const NIB_CUT = 'M501.4 522.5L359 689.8L369 698.2L511.3 531A28 28 0 1 0 501.4 522.5Z'
const NIB_CAP = 'M659 216L784 322L726 377L617 283Z'
const SPARK_LARGE =
  'M331 657C334 712 344 728 390 735C344 742 334 758 331 812C328 758 318 742 273 735C318 728 328 712 331 657Z'
const SPARK_SMALL =
  'M266 625C267 644 271 648 284 650C271 652 267 656 266 675C265 656 261 652 248 650C261 648 265 644 266 625Z'

// The nib uses the current text colour (navy in light mode, near-white in dark),
// the sparks stay amber.
export default function BrandMark({ size = 28, className = '' }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="226 200 580 620"
      aria-hidden="true"
      focusable="false"
      className={`shrink-0 ${className}`}
    >
      <g fill="currentColor">
        <path d={NIB_CAP} />
        <path d={NIB_BODY + NIB_CUT} fillRule="evenodd" />
      </g>
      <path d={SPARK_LARGE} fill={BRAND_AMBER} />
      <path d={SPARK_SMALL} fill={BRAND_AMBER} />
    </svg>
  )
}

// Logo + serif wordmark, as shown at the top of the sidebars.
export function BrandLockup({ className = '' }) {
  return (
    <span className={`flex min-w-0 items-center gap-2 ${className}`}>
      <BrandMark size={28} className={BRAND_INK} />
      <span className="brand-wordmark min-w-0 truncate text-slate-900">Ideoscribe</span>
    </span>
  )
}

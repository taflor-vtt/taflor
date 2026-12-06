"""Draw the demo table's travel map (travel-map.svg) from code.

The road runs from the village (lower left) past the forest and over the river to the outpost
on the hill (upper right); the lake lies lower right. The positions match the fractions in
scene.js (REGION_*), which draws the route, the markers and the lake's name on top. Own work
for Taflor, no outside artwork. Run: python3 website/demo/travel_map.py > website/demo/travel-map.svg
"""

import math
import random

W, H = 1440, 966


def main():
    random.seed(7)
    out = []
    a = out.append
    a(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">'
    )
    a("  <!-- The demo table's travel map, drawn by website/demo/travel_map.py. -->")
    a("""  <defs>
    <filter id="paper" x="0" y="0" width="100%" height="100%">
      <feTurbulence type="fractalNoise" baseFrequency=".008 .011" numOctaves="4" seed="3"/>
      <feColorMatrix values="0 0 0 0 .45  0 0 0 0 .33  0 0 0 0 .16  0 0 0 .55 -.12"/>
    </filter>
    <filter id="fibre" x="0" y="0" width="100%" height="100%">
      <feTurbulence type="fractalNoise" baseFrequency=".9" numOctaves="2" seed="5"/>
      <feColorMatrix values="0 0 0 0 .35  0 0 0 0 .25  0 0 0 0 .12  0 0 0 .18 0"/>
    </filter>
    <filter id="rough" x="-5%" y="-5%" width="110%" height="110%">
      <feTurbulence type="fractalNoise" baseFrequency=".02" numOctaves="2" seed="9"/>
      <feDisplacementMap in="SourceGraphic" scale="14"/>
    </filter>
    <radialGradient id="vignette" cx="50%" cy="50%" r="72%">
      <stop offset="60%" stop-color="#5a3d17" stop-opacity="0"/>
      <stop offset="100%" stop-color="#5a3d17" stop-opacity=".38"/>
    </radialGradient>
    <linearGradient id="water" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#7d9c9a"/>
      <stop offset="1" stop-color="#5f817f"/>
    </linearGradient>
  </defs>""")
    a(f'  <rect width="{W}" height="{H}" fill="#e7d6b0"/>')
    a(f'  <rect width="{W}" height="{H}" filter="url(#paper)"/>')
    a(f'  <rect width="{W}" height="{H}" filter="url(#fibre)"/>')

    # The lake, lower right.
    a('  <g filter="url(#rough)">')
    a(
        '    <path d="M1010 640 C1060 590 1180 585 1250 610 C1330 640 1390 700 1380 780 C1372 850 1290 900 1190 900 C1090 902 1000 870 975 800 C955 740 970 680 1010 640 Z" fill="url(#water)" stroke="#4d6b69" stroke-width="5"/>'
    )
    a(
        '    <path d="M1040 700 C1100 670 1180 668 1240 690 M1030 780 C1100 760 1200 762 1300 790 M1080 850 C1150 838 1220 840 1290 856" fill="none" stroke="#9fbab6" stroke-width="3" stroke-linecap="round" opacity=".7"/>'
    )
    a("  </g>")

    # The river, from the north down into the lake, under the road's bridge.
    river = "M690 -10 C700 90 650 170 700 260 C745 340 790 400 770 470 C752 535 800 600 880 640 C930 664 975 680 1010 690"
    a(
        f'  <path d="{river}" fill="none" stroke="#4d6b69" stroke-width="22" stroke-linecap="round" filter="url(#rough)" opacity=".9"/>'
    )
    a(
        f'  <path d="{river}" fill="none" stroke="#7d9c9a" stroke-width="12" stroke-linecap="round" filter="url(#rough)"/>'
    )
    a('  <g transform="translate(768 468) rotate(-18)">')
    a(
        '    <rect x="-34" y="-13" width="68" height="26" rx="4" fill="#cbb994" stroke="#5a4526" stroke-width="4"/>'
    )
    a(
        '    <path d="M-26 -13 v26 M-10 -13 v26 M6 -13 v26 M22 -13 v26" stroke="#8a7350" stroke-width="2.5"/>'
    )
    a("  </g>")

    # Hills around the outpost, upper right.
    for x, y, w, h in [
        (1060, 230, 150, 70),
        (1250, 250, 170, 90),
        (1330, 150, 130, 60),
        (1140, 330, 120, 55),
        (1370, 360, 120, 50),
        (960, 140, 110, 45),
    ]:
        a(
            f'  <path d="M{x - w / 2:.0f} {y:.0f} Q{x:.0f} {y - h:.0f} {x + w / 2:.0f} {y:.0f}" fill="#d9c391" stroke="#6b5434" stroke-width="5" stroke-linecap="round"/>'
        )
        a(
            f'  <path d="M{x - w / 6:.0f} {y - h * 0.42:.0f} Q{x + w / 12:.0f} {y - h * 0.3:.0f} {x + w / 5:.0f} {y - h * 0.12:.0f}" fill="none" stroke="#8a7350" stroke-width="3" stroke-linecap="round"/>'
        )
    # The outpost on its hill.
    a(
        '  <path d="M1110 170 Q1195 60 1285 170" fill="#d9c391" stroke="#6b5434" stroke-width="5"/>'
    )
    a(
        '  <rect x="1172" y="104" width="46" height="40" fill="#bfa77a" stroke="#4a3a22" stroke-width="4"/>'
    )
    a(
        '  <rect x="1186" y="86" width="18" height="22" fill="#bfa77a" stroke="#4a3a22" stroke-width="4"/>'
    )

    def forest(count, xs, ys, spacing, keep=lambda x, y: True):
        crowns = []
        for _ in range(count):
            x, y = random.uniform(*xs), random.uniform(*ys)
            if keep(x, y) and all(
                math.hypot(x - cx, y - cy) > spacing for cx, cy in crowns
            ):
                crowns.append((x, y))
        for x, y in sorted(crowns, key=lambda p: p[1]):
            r = random.uniform(13, 18)
            a(
                f'  <circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.0f}" fill="#7f8f55" stroke="#45502b" stroke-width="3"/>'
            )
            a(
                f'  <path d="M{x:.0f} {y + r:.0f} v{r * 0.6:.0f}" stroke="#45502b" stroke-width="3"/>'
            )

    def off_road(x, y):
        # The route runs from (274, 715) to (590, 522) through the forest.
        road_y = 715 + (x - 274) / (590 - 274) * (522 - 715)
        return not (abs(y - road_y) < 70 and 250 < x < 640)

    forest(400, (330, 690), (560, 900), 30, off_road)
    forest(200, (250, 600), (80, 330), 32)

    # The village's fields and houses, lower left.
    a('  <g stroke="#6b5434" stroke-width="3">')
    for x, y, w, h, r in [
        (70, 780, 110, 70, -8),
        (95, 660, 90, 60, 6),
        (210, 820, 120, 60, 4),
        (40, 870, 120, 60, -3),
    ]:
        turn = f'transform="rotate({r} {x + w / 2} {y + h / 2})"'
        a(f'    <rect x="{x}" y="{y}" width="{w}" height="{h}" fill="#d8c98f" {turn}/>')
        a(
            f'    <path d="M{x + 10} {y + h / 3:.0f} h{w - 20} M{x + 10} {y + 2 * h / 3:.0f} h{w - 20}" stroke="#b5a067" {turn}/>'
        )
    a("  </g>")
    for x, y in [(160, 720), (196, 748), (226, 716), (178, 770), (140, 752)]:
        a(
            f'  <path d="M{x - 11} {y} v-14 l11 -10 l11 10 v14 z" fill="#c9a874" stroke="#4a3a22" stroke-width="3" stroke-linejoin="round"/>'
        )

    # A compass rose, upper left.
    cx, cy = 120, 130
    a(
        f'  <g transform="translate({cx} {cy})" stroke="#4a3a22" stroke-width="2.5" stroke-linejoin="round">'
    )
    a('    <circle r="44" fill="none" stroke-width="2"/>')
    a('    <path d="M0 -62 L9 0 L0 62 L-9 0 Z" fill="#e7d6b0"/>')
    a('    <path d="M0 -62 L9 0 L-9 0 Z" fill="#7a2f22"/>')
    a('    <path d="M-62 0 L0 -9 L62 0 L0 9 Z" fill="#e7d6b0"/>')
    a("  </g>")
    a(
        f'  <path d="M{cx - 9} {cy - 72} v-22 l18 22 v-22" fill="none" stroke="#4a3a22" stroke-width="4" stroke-linejoin="round"/>'
    )

    a(f'  <rect width="{W}" height="{H}" fill="url(#vignette)"/>')
    a(
        f'  <rect x="14" y="14" width="{W - 28}" height="{H - 28}" fill="none" stroke="#6b5434" stroke-width="4"/>'
    )
    a("</svg>")
    print("\n".join(out))


if __name__ == "__main__":
    main()

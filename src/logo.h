#pragma once

// Logo in the style of "bumblebxx FLEX", subline "BROADCAST".
// Colors: lime #8BE022, white, orange #F5A01E, steel blue #4682B4, red #E5322D

// Bee icon (also used as favicon)
#define BEE_ICON_BODY \
    "<defs><clipPath id=bb><ellipse cx='24' cy='28' rx='13' ry='9'/></clipPath></defs>" \
    "<ellipse cx='19' cy='12' rx='5' ry='8' transform='rotate(-20 19 12)' fill='none' stroke='#8BE022' stroke-width='2.6'/>" \
    "<ellipse cx='27' cy='11' rx='4.5' ry='7.5' transform='rotate(18 27 11)' fill='none' stroke='#8BE022' stroke-width='2.6'/>" \
    "<ellipse cx='24' cy='28' rx='13' ry='9' fill='#8BE022'/>" \
    "<g clip-path='url(#bb)' fill='#1B2129'><rect x='21' y='15' width='3' height='26'/><rect x='28' y='15' width='3' height='26'/></g>" \
    "<polygon points='36.5,26 42,28 36.5,30' fill='#8BE022'/>" \
    "<circle cx='9.5' cy='26' r='6.5' fill='#8BE022'/><circle cx='7.5' cy='24.5' r='1.6' fill='#1B2129'/>" \
    "<path d='M36 8a7 7 0 0 1 4 6' fill='none' stroke='#8BE022' stroke-width='2.4' stroke-linecap='round'/>" \
    "<path d='M38 2.5a13 13 0 0 1 7.5 11' fill='none' stroke='#8BE022' stroke-width='2.4' stroke-linecap='round'/>"

static const char LOGO_ICON_SVG[] =
    "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 48 40'>" BEE_ICON_BODY "</svg>";

// Full logo for the header (inline).
// Widths fixed via textLength: "bumblebxx" ends at x=224 and "BROADCAST" ends exactly there
// (right-aligned with the last "e"), regardless of the browser font.
static const char LOGO_FULL_SVG[] =
    "<svg class=logo xmlns='http://www.w3.org/2000/svg' viewBox='0 0 228 56' role=img aria-label='bumblebxx broadcast'>"
    "<g transform='translate(0 8)'>" BEE_ICON_BODY "</g>"
    "<text x='52' y='34' textLength='172' lengthAdjust='spacingAndGlyphs' "
    "font-family='Nunito,Arial Rounded MT Bold,Arial,sans-serif' font-weight='800' font-size='31' "
    "fill='#8BE022'>bumblebxx</text>"
    "<line x1='56' y1='47' x2='124' y2='47' stroke='#8BE022' stroke-width='2.6' stroke-linecap='round'/>"
    "<text x='132' y='51' textLength='92' lengthAdjust='spacing' font-family='Arial,sans-serif' font-weight='800' "
    "font-size='10.5' fill='#8BE022'>BROADCAST</text>"
    "</svg>";

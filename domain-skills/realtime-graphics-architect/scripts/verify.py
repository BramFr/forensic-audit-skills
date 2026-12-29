#!/usr/bin/env python3
"""Deterministic verifier for modular 176-layer realtime-graphics-architect."""
from __future__ import annotations

import re
import sys
import unicodedata
from pathlib import Path

RUNTIME_MEDIA = ("ENGINE_CODE", "SYSTEM_ARCHITECTURE")
MAX_REF_BYTES, MAX_AUX_BYTES, TOTAL_LAYERS = 8200, 6000, 176
MODULAR_REFS = (
    "00-router-and-discovery.md", "01-art-materials-lighting-film.md",
    "02-nature-sky-water-foliage-terrain.md", "03-dcc-blender-web3d-scroll.md",
    "04-animation-characters-feel-audio.md", "05-performance-architecture-profiling.md",
    "06-aaa-shadows-optics-worldbuilding.md",
)
MODULE_GROUPS: dict[str, tuple[tuple[str, tuple[int, ...]], ...]] = {
    MODULAR_REFS[1]: (("Domain A", (*range(1, 4), *range(43, 50), *range(99, 103))), ("Domain B", (*range(4, 16), *range(50, 64), *range(103, 113)))),
    MODULAR_REFS[2]: (("Domain D", (*range(21, 29), *range(70, 76), *range(113, 127))),),
    MODULAR_REFS[3]: (("Domain H", tuple(range(127, 141))),),
    MODULAR_REFS[4]: (("Domain C", (*range(16, 21), *range(64, 70), 141, 142)), ("Domain E", (*range(29, 33), *range(76, 81), *range(143, 147))), ("Domain F", (*range(33, 37), *range(81, 85)))),
    MODULAR_REFS[5]: (("Domain G", (*range(37, 43), *range(85, 99), 147, 148)),),
    MODULAR_REFS[6]: (("Domain I", tuple(range(149, 177))),),
}
IMAGE_FORBIDDEN_LAYERS = frozenset({
    *range(16, 21), *range(30, 36), *range(37, 43), *range(64, 70),
    *range(70, 75), *range(78, 84), *range(85, 99), 132, 133, *range(135, 140), *range(141, 149),
    159, 161, 164, 171, 172, 173, 174, 176,
})
BANNED_SKILL_TOKENS = (">8.5", "> 8.5", "9,500", "9500", "raw.githubusercontent.com", "DRACoader")

_c = lambda p, f=0: re.compile(p, f)
I, M = re.IGNORECASE, re.MULTILINE
_LINEBREAK_RE = _c(r"\r\n?|[\x0b\x0c\x1c-\x1f\x85\u2028\u2029]")
_FILLER_INVIS = frozenset(
    "\u00ad\u034f\u115f\u1160\u200b\u200c\u200d\u200e\u200f\u2060\u2800\u3164\ufeff\ufffd"
    + "".join(chr(c) for c in range(0xFE00, 0xFE10))
)
_ELLIPSIS_RE = _c(r"\u2026|\.{2,}")
_TILDE_RANGE_RE = _c(r"(?<=\d)\s*~\s*(?=#?\d)")
_PUNCT_TRANS = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201b": "'", "\u2032": "'",
    "\u201c": '"', "\u201d": '"', "\u201f": '"', "\u2033": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2015": "-", "\u2212": "-",
    "\u223c": "~", "\u301c": "~", "\uff5e": "~",
})

FM_RE = _c(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)
COMPILED_DOMAIN_RE = _c(r"^compiled_domain\s*:\s*true(?:\s*#.*)?$", I | M)
NOT_WHEN_RE = _c(r"\bNOT_WHEN:\s*\S+")
MEDIUM_RE = _c(r"\bTARGET_MEDIUM\s*[:=]\s*(IMAGE_RENDER|VIDEO_SHOT|ENGINE_CODE|INTERACTIVE_APP_OR_UI|SYSTEM_ARCHITECTURE)\b")
STYLE_RE = _c(r"\bART_DIRECTION\s*[:=]\s*(PHOTOREAL_PBR|STYLIZED_NPR|CLEAN_FUNCTIONAL_UX)\b")
FRAMETIME_RE = _c(r"\b(\d+(?:\.\d+)?)\s*(ms|fps)\b", I)
HARD_BUDGETS_LINE_RE = _c(r"^\s*(?:[-*+]\s*)?(?:\*\*)?HARD_BUDGETS(?:\*\*)?\s*[:=]")
VRAM_RE = _c(
    r"(?:\b(?:VRAM|(?:GPU|video|graphics)\s+memory)(?:\s+budget|\s+ceiling)?\s*[:=]?\s*(?:<=|<)?\s*(\d+(?:\.\d+)?)\s*(Mi?B|Gi?B)\b"
    r"|\b(\d+(?:\.\d+)?)\s*(Mi?B|Gi?B)\s+(?:VRAM|(?:GPU|video|graphics)\s+memory)\b)",
    I,
)
BUDGET_EXCL_RE = _c(
    r"\b(?:hitstop|freeze|coyote|buffer|input|debounce|delay|pre-delay|latency|audio|reverb|voice|"
    r"fade|fade-in|fade-out|shutter|transition|window|spike|stall|hitch|drop(?:ped|s)?|"
    r"minimum|min|at[- ]least|floor|exceed(?:s|ed|ing)?|over|above|beyond|unbounded|"
    r"cannot|can't|won't|don't|do\s+not|unable|fail(?:s|ed)?|missing|lack(?:s|ing)?|"
    r"never|without|avoid|no|not)\b|>=\s*\d",
    I,
)
_SENTENCE_DELIM_RE = _c(r"(?<!\d)\.(?!\d)|[;\n]")
_TRAILING_BUDGET_NEG_RE = _c(
    r"^\s*(?:(?:but|yet|however|though|although|currently|still|now|actually|practically|effectively)\s+)*"
    r"(?:not\b|never\b|unbounded\b|unguaranteed\b|unverified\b|unmet\b|"
    r"minimum\b|at[- ]least\b|exceed\w*|fail\w*|cannot\b|won't\b)",
    I,
)
TAG_RE = _c(r"\[(?:APPLY|ADAPT|SKIP)\]", I)
HEADING_RE = _c(r"^\s*#+\s")
NEW_BULLET_RE = _c(r"^\s*(?:[-*+]|\d+\.)\s")
CLAUSE_SPLIT_RE = _c(r";|(?=\[(?:APPLY|ADAPT|SKIP)\])", I)
HEX_COLOR_RE = _c(r"(?<!\w)#(?:(?=[0-9]*[a-fA-F])(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6})|([0-9])\1{5}(?:\1{2})?)\b")
_MALFORMED_HASH_RE = _c(r"(?<!\w)#(\d+[A-Za-z_]\w*)")
_MALFORMED_TILDE_SPAN_RE = _c(r"(?<!\w)#?(\d+\s*~\s*~+\s*#?\d+)")
_MALFORMED_SPAN_SUFFIX_RE = _c(
    r"(?:(?<!\w)#|\blayers?\s+#?)\d+[^.;()\n]*?(?:,|\band\b|\bor\b|&|/|\+|-|\.\.|\bto\b|\bthrough\b|\bthru\b)\s*#?(\d+[A-Za-z_]\w*)",
    I,
)
_SPAN_ITEM = r"\d+(?:\s*(?:-|\.\.|\bto\b|\bthrough\b|\bthru\b)\s*#?\d+)?(?![A-Za-z_])"
_SPAN_SEP = r"\s*(?:,\s*(?:(?:\band\b|\bor\b)\s*)?|\band\b|\bor\b|&|/|\+)\s*#?"
LAYER_SPAN_RE = _c(rf"(?:(?<!\w)#|\blayers?\s+#?)({_SPAN_ITEM}(?:{_SPAN_SEP}{_SPAN_ITEM})*)", I)
_SPAN_SPLIT_RE = _c(_SPAN_SEP, I)
_RANGE_ITEM_RE = _c(r"^(\d+)\s*(?:-|\.\.|\bto\b|\bthrough\b|\bthru\b)\s*#?(\d+)$", I)
_LEADING_BARE_SPAN_RE = _c(
    rf"^\s*({_SPAN_ITEM}(?:{_SPAN_SEP}{_SPAN_ITEM})*)(?!\.\d|[A-Za-z_%])\b",
    I,
)
_UNITS_MULTI = r"ms|fps|kb|kib|mb|mib|gb|gib|hz|khz|mhz|ghz|px|pt|dp|rem|em|vw|vh|svh|dvh|bpp|lux|nits|ev|db|stops|deg|rad"
_UNITS_SHORT = r"k|m|x|s|p|bit|st|nd|rd|th"
_LEADING_UNIT_RE = _c(rf"^\s*(?:(?:{_UNITS_MULTI})\b|%)", I)
_UNIT_TOKEN_RE = _c(rf"^(?:\d+(?:\.\d+)?(?:(?:{_UNITS_MULTI}|{_UNITS_SHORT})|%)|[23]d|\d+x\d+)$", I)
_LEADING_DEC_UNIT_RE = _c(
    rf"^\s*(?:\d+(?:\.\d+)?(?:\s*(?:(?:{_UNITS_MULTI})\b|%(?!\w))|(?:{_UNITS_SHORT})\b|x\d+\b)|\d+(?:\.\d+)?\s+s\b|\d+\.\d+\s+(?:m|k|x)\b)",
    I,
)
_LEADING_BARE_MALFORMED_RE = _c(
    r"^\s*(?:\d+\s*(?:-|\.\.|\bto\b|\bthrough\b|\bthru\b)\s*#?)?(\d+(?:\.\d+)?[A-Za-z_]\w*)",
    I,
)
_BARE_SEP_RE = _c(r"^\s*(?:,\s*(?:(?:\band\b|\bor\b)\s*)?|\band\b|\bor\b|&|/|\+|-|\.\.|\bto\b|\bthrough\b|\bthru\b)\s*#?", I)
_MAX_EXPANDED_IDS = 5000
_MAX_STDIN_BYTES = 2 * 1024 * 1024
_BULLET_LAYER_RE = _c(r"^\s*(\d+)\.\s")
_FENCE_RE = _c(r"^ {0,3}(`{3,}|~{3,})")
PBR_RE = _c(r"(?:\bPBR\b|(?<!\d)#(?:5|50|51|103)\b|^\s*(?:5|50|51|103)\.\s|KHR_materials_|OpenPBR|microfacet\s+GGX)", I)
NPR_RE = _c(r"(?:\bNPR\b|cel[- ]?shad|kuwahara|matcap|sobel|cross[- ]?hatch|\btoon\b|(?<!\d)#(?:3|43|44|45)\b|^\s*(?:3|43|44|45)\.\s)", I)
_DEFERRED_NEG_ATOM = r"(?<!\bon )(?<!\bin )(?<!\bof )(?<!\bfor )(?<!\bvia )(?<!\bwith )(?<!\busing )deferred(?![ \t]+(?:shading|pipeline|rendering|renderer|decals?))"
_PHASE5_UN_STEMS = (
    r"un-?(?:verified|tested|checked|confirmed|bounded|available|resolved|safe|sure|met|known|"
    r"finished|done|clear|proven|validated|backed|grounded|supported|mounted|rendered|passing|"
    r"compliant|stable|reliable|able|implemented|measured|profiled|reviewed|optimized|"
    r"satisfied|realistic|calibrated|run|initialized)"
)
CLAUSE_NEG_RE = _c(
    r"\b(?:avoid(?:ed|ing)?|no(?:\s+longer)?|none|not|never|without|cannot|can't|won't|don't|do\s+not|"
    r"refuse[ds]?|skip(?:ped|ping)?|omit(?:ted|ting)?|reject(?:ed|ing)?|disabl(?:e|ed|ing)|forg(?:o|one)|neither|nor|unless|"
    rf"removed|dropped|deprecated|cut|{_DEFERRED_NEG_ATOM}|on[ \t]+hold|shelved|paused|postponed|unavailable|forbidden|banned|prohibited|eliminated|revoked|cancell?ed)\b",
    I,
)
HYBRID_NON_RE = _c(r"\b(?:non|un)[\s-]*hybrid\b", I)
HYBRID_WORD_RE = _c(r"\bhybrid\b", I)
HYBRID_POS_RE = _c(
    r"\bhybrid\s+(?:pbr[\s/+&-]+npr|npr[\s/+&-]+pbr|stylized|cel(?:[- ]?shad\w*)?|toon|look[- ]?dev)\b"
    r"|\b(?:pbr[\s/+&-]+npr|npr[\s/+&-]+pbr)\s+hybrid\b"
    r"|\bexplicit\s+hybrid\b",
    I,
)
DYN_GI_RE = _c(r"(?:\bSDFGI\b|\bLumen\b|\bDDGI\b|\bSSGI\b|\bsurfel[\s-]+gi\b|\bscreen[- ]space\s+(?:gi|global\s+illumination)\b|ReSTIR\s+(?:GI|PT)|radiance\s+cascades|\bdynamic\s+GI\b|(?<!\d)#(?:59|60|108)\b|^\s*(?:59|60|108)\.\s)", I)
BAKE_RE = _c(r"(?:light\s+bak(?:e|ing)|(?:static\s+)?lightmaps?\b|baked\s+(?:light(?:map|s|ing)?|gi|irradiance))", I)
SPLIT_NON_RE = _c(r"\b(?:unsplit|no[\s-]*split)\b", I)
SPLIT_WORD_RE = _c(r"\b(?:split|(?:separate|different)\s+lights?)\b", I)
SPLIT_POS_RE = _c(r"\bsplit(?:\s+(?:gi|lighting|illumination))?\s+(?:across|between)\s+(?:separate|different)\s+lights?\b", I)
CLUSTERED_RE, DEFERRED_RE, VISBUF_RE = _c(r"clustered\s+forward\+?", I), _c(r"\bdeferred\b(?!\s+(?:&\s+mesh\s+)?decals?)", I), _c(r"visibility\s+buffer", I)
_PIPE_NAME = r"(?:clustered\s+forward\+?|g-buffer\s+deferred|deferred|visibility\s+buffer)"
PIPE_CLAUSE_NEG_RE = _c(r"\b(?:do\s+not|don't|won't|cannot|can't|never|not|no|none|neither|nor|unless|avoid|refuse|skip|omit|without)\b", I)
PIPE_CHOICE_KW_RE = _c(r"\b(?:choose|select|pick|use|instead\s+of|only|exclusively|single)\b", I)
PIPE_COND_EXCL_RE = _c(r"\b(?:neither|nor|unless|none\s+of)\b", I)
PIPE_EXCL_WORD_RE = _c(r"\b(?:disabled|excluded)\b", I)
PIPE_SINGLE_CHOICE_RE = _c(
    rf"\b(?:choose|select|pick|use)\s+(?:(?:only|exclusively|a\s+single)\s+({_PIPE_NAME})(?!\w)|({_PIPE_NAME})\s+(?:only|exclusively)\b)",
    I,
)
PIPE_INSTEAD_RE = _c(rf"\b({_PIPE_NAME})\s+instead\s+of\s+({_PIPE_NAME})(?!\w)", I)
PIPE_EXCLUDED_RE = _c(rf"\b({_PIPE_NAME})(?:\s+shading|\s+pipeline)?\s+(?:is\s+|are\s+)?(?:disabled|excluded)\b", I)
PIPE_EXCL_NEG_BEFORE_RE = _c(r"\b(?:no|none|not|never|without|neither|unless|don't|won't|cannot|can't|do\s+not)\b", I)
_BOTH_NON_EXEMPT_W = rf"(?:{_PIPE_NAME}|for|on|in|to|at|across|during|under|with|by|over|into|from|while|when|simultaneously|concurrently|pipelines?|paths?|renderers?)"
_BOTH_PRONOUN_COACT_RE = _c(
    r"\bboth[ \t]+(?:(?:are|is|get(?:s)?|(?:will|can|may|should|must)[ \t]+(?:be|remain|stay|run)|remain(?:s)?|stay(?:s)?|keep(?:s)?|continue(?:s)?(?:[ \t]+to[ \t]+(?:be|stay|remain))?|kept|left|turned|switched)[ \t]+)*"
    r"(?:(?:currently|still|now|simultaneously|concurrently|also|actively)[ \t]+)*"
    r"(?:enabled|active|activated|running|on|in[ \t]+use|simultaneously|concurrently)\b"
    r"|\bboth[ \t]+(?:(?:will|can|may|should|must|still|also|now|currently|actively|continue(?:s)?[ \t]+to)[ \t]+)*run(?:s|ning)?(?!-times?\b)\b",
    I,
)
PIPE_COACT_RE = _c(
    rf"\b(?:alongside|together\s+with|plus|along\s+with)\s+(?:g-buffer\s+)?{_PIPE_NAME}\b"
    rf"|\b{_PIPE_NAME}\s+(?:alongside|together\s+with)\b"
    rf"|\bboth[ \t]+(?:{_PIPE_NAME}|(?:shading\s+)?pipelines?|paths?|renderers?)\b"
    rf"|\b(?:enable[ds]?|enabling|activat(?:e[ds]?|ing)|run(?:ning)?|keep(?:ing)?|use|using|ship(?:ping)?|turn(?:ing)?[ \t]+on)[ \t]+both\b(?![ \t]+(?!{_BOTH_NON_EXEMPT_W}\b)\w+[ \t]+and[ \t]+(?!{_BOTH_NON_EXEMPT_W}\b)\w+)"
    rf"|\b(?:{_PIPE_NAME}|(?:shading\s+)?pipelines?|(?:shading|render(?:ing)?|lighting|geometry)\s+(?:paths?|renderers?))\s+(?:shading\s+|pipeline\s+)?(?:is\s+|are\s+|both\s+)?(?:remains?\s+|kept\s+|stays?\s+|left\s+|get(?:s)?\s+)?(?:enabled|active|activated|running|on|in[ \t]+use|simultaneously|concurrently)\b"
    rf"|\bwith\s+(?:g-buffer\s+)?{_PIPE_NAME}\b(?!\s+(?:shading\s+|pipeline\s+)?(?:is\s+|are\s+)?(?:disabled|excluded))",
    I,
)
_NONPIPE_EXCL = r"clustered\+?|forward|deferred|visibility|vis[-_]?buf(?:fer)?|v-?buf|vb|cf\+?|f\+|gb|g[-/_]?buf(?:fers?)?|pipeline|pipelines|path|paths|renderer|renderers|modes?|backends?|systems?|techniques?|passes?|stages?"
_NONPIPE_PAIR_BEFORE_BOTH_RE = _c(
    rf"(?<![A-Za-z0-9_+./-])(?!(?:[A-Za-z0-9_+.-]+/)*(?:{_NONPIPE_EXCL})(?![A-Za-z0-9_+./-]))([A-Za-z0-9_+./-]+)[ \t]+and[ \t]+(?!(?:[A-Za-z0-9_+.-]+/)*(?:{_NONPIPE_EXCL})(?![A-Za-z0-9_+./-]))([A-Za-z0-9_+./-]+)[ \t]*[:,-][ \t]*$",
    I,
)
PIPE_COACT_REM_RE = _c(
    rf"\b(?:enable[ds]?|enabling|activat(?:e[ds]?|ing)|render(?:ing)?|run(?:ning)?|using)\s+(?:both\s+)?(?:g-buffer\s+)?{_PIPE_NAME}\b",
    I,
)
PIPE_CONTRAST_RE = _c(r"\b(?:vs\.?|versus|instead\s+of|(?:preferred|chosen|selected|picked)\s+over|rather\s+than)\b", I)
SLOP_RE = _c(r"(?:make\s*it\s+realistic|make\s*it\s+epic|8k\s*hyper[\s-]*detailed|fix\s+the\s+lag|\bcinematic\b)", I)
CRAFT_SLOP_RE = _c(
    r"(?:(?:primitive|procedural)[\s-]+(?:box(?:es)?|cylinders?|cubes?|spheres?|cones?|torus|tori|capsules?|planes?)"
    r"|unbeveled[\s-]+(?:box(?:es)?|cubes?|meshes?|geometry)"
    r"|4-plane[\s-]+box[\s-]+env|flat[\s-]+(?:solid-color[\s-]+materials?|uniform[\s-]+albedo)"
    r"|(?:over-smoothed[\s-]+|smoothed[\s-]+)?voxel[\s-]+blobs?|smoothed[\s-]+blobs?)",
    I,
)
CLAUSE_DELIM_RE = _c(r"(?<!\d)\.(?!\d)|[;,!:]")
_OUTER_NEG_RE = _c(
    r"\b(?:do\s+not|don't|never|cannot|can't|won't|not|no|refuse(?:\s+to)?|stop|quit|hardly|"
    r"fail(?:s|ed|ing)?\s+to|impossible\s+to|unlikely\s+to|instead\s+of|rather\s+than)\b",
    I,
)
_PROHIBIT_MODS_BASE = (
    r"(?:\s+(?:any|vague|prescriptive|ai[- ]?slop|plastic[- ]?toy"
    r"|buzzwords?(?:\s+like|\s+such\s+as)?|shortcuts?(?:\s+like|\s+such\s+as)?"
    r"|over-smoothed))*"
)
_PROHIBIT_MODS_ROUGH = (
    r"(?:\s+(?:any|vague|prescriptive|ai[- ]?slop|plastic[- ]?toy"
    r"|buzzwords?(?:\s+like|\s+such\s+as)?|shortcuts?(?:\s+like|\s+such\s+as)?"
    r"|roughness\s+\d+(?:\.\d+)?|over-smoothed))*"
)
_PROHIBIT_ALLOW_ROUGH = (
    r"(?:^|[\s(])(?:avoid(?:ing)?(?:\s+using)?|never(?:\s+(?:use|ship|emit|build|rely\s+on|allow|accept))?|no)"
)
_PROHIBIT_STRICT = (
    r"(?:^|[\s(])(?:do\s+not\s+(?:use|ship|emit|build|rely\s+on|allow|accept)"
    r"|don't\s+(?:use|ship|emit|build|rely\s+on|allow|accept)"
    r"|forbid(?:den)?|ban(?:ned)?|prohibit(?:ed)?|reject(?:ing)?|without(?:\s+using)?)"
)
_PROHIBIT_FULL = rf"(?:{_PROHIBIT_ALLOW_ROUGH}{_PROHIBIT_MODS_ROUGH}|{_PROHIBIT_STRICT}{_PROHIBIT_MODS_BASE})"
_CRAFT_IS_NOT = (
    r"(?:^|[\s(])(?:(?:hero|scene|asset|target)\s+)?(?:geometry|mesh(?:es)?|models?|assets?|hero|silhouettes?|surfaces?)\s+(?:is|are)\s+not"
)
SLOP_PROHIBIT_RE = _c(rf"{_PROHIBIT_FULL}\s*$", I)
CRAFT_PROHIBIT_RE = _c(rf"(?:{_PROHIBIT_FULL}|{_CRAFT_IS_NOT}{_PROHIBIT_MODS_BASE})\s*$", I)
COMPOUND_CRAFT_OR_RE = _c(rf"(?:{_PROHIBIT_FULL}|{_CRAFT_IS_NOT}{_PROHIBIT_MODS_BASE})\s+{CRAFT_SLOP_RE.pattern}\s+or\s+(?:over-smoothed\s+)?$", I)
LAYER_NUM_RE = _c(r"^(\d+)\.\s+\*\*", M)
RUBRIC_WEIGHT_RE = _c(r"^\d+\.\s+\*\*[^*\n]+\((\d+)%\):", M)
IMAGE_SKIP_LINE_RE = _c(r"^\s*-\s*`?IMAGE_RENDER`?.*?Skip\s+runtime\s+systems\s*\(([^)]+)\)", I | M)
PHASE5_HDR_RE = _c(r"^(#{1,4})\s+.*(?:phase\s*5|anti-slop\s+verification)", I | M)
PHASE5_NEG_HDR_RE = _c(r"\b(?:not|no|without|bypass\w*|skip\w*|omit\w*|fake|pending|todo|tbd|draft|unverified|fail\w*|broken)\b", I)
PHASE5_BAD_BODY_RE = _c(
    r"\b(?:skip(?:ped|ping)?|omit(?:ted)?|ignore[ds]?|pending|later|will\s+verify|"
    r"non-(?:compliant|conforming|verified|passing)|"
    r"not\s+(?:yet\s+)?(?:verified|confirmed|passed|compliant|done|passing|complete|met|ok|green|valid|checked|run|tested)|"
    r"cannot\s+be\s+(?:verified|confirmed|tested|checked)|"
    r"nothing\s+(?:verified|confirmed|checked|tested)|"
    r"(?:did\s+not|didn't|does\s+not|doesn't|will\s+not|won't)\s+(?:pass|hold|verify|comply)|"
    r"never\s+(?:verified|checked|run|tested|confirmed)|"
    rf"fail(?:ed|ing|s)?|false(?![ \t]+colou?r)|broken|blocked|{_DEFERRED_NEG_ATOM}|todo|tbd|n/a|"
    r"incomplete|partial(?:ly)?|reverted|regressed|corrupt|timed\s+out|"
    r"fake|mocked|stubbed|hardly|barely|assumed|supposedly|placeholder|"
    rf"{_PHASE5_UN_STEMS})\b"
    r"|\bconflicts?\s+(?:present|found|remain(?:s|ing)?|exist(?:s|ing)?|detected)\b",
    I,
)
PHASE5_AFFIRM_RE = _c(r"(?<!\bnot\s)(?<!\bnever\s)\b(?:verified|confirmed|passed|compliant|holds)\b", I)
_PHASE5_CLAUSE_NEG_RE = _c(
    r"\b(?:not|never|no|none|nothing|neither|nor|cannot|can't|won't|don't|doesn't|didn't|"
    rf"non|{_PHASE5_UN_STEMS}|partial\w*|incomplete|pending|missing|lack\w*|fail\w*|broken|blocked|{_DEFERRED_NEG_ATOM}|"
    r"needs|still\s+to|yet\s+to|unable|"
    r"fake|mocked|stubbed|hardly|barely|assumed|supposedly|placeholder)\b",
    I,
)


_MD_STRIP_NO_TILDE_RE = _c(r"[*`]+|(?<!\w)_+|_+(?!\w)")
_TILDE_MULTI_RE = _c(r"~{2,}")
_TILDE_SPLIT_MULTI_RE = _c(r"~\s*~+")


def _strip_md(text: str) -> str:
    """Strip markdown emphasis/code delimiters and fold multi-tildes to spaces."""
    return _TILDE_MULTI_RE.sub(" ", _MD_STRIP_NO_TILDE_RE.sub("", text))


def _strip_fenced_blocks(text: str) -> str:
    """Mask fenced code blocks (``` or ~~~) to empty lines while preserving 1:1 line count."""
    out: list[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    for ln in text.split("\n"):
        fm_line = _FENCE_RE.match(ln)
        if fm_line:
            tok = fm_line.group(1)
            if not in_fence:
                if tok[0] == "`" and "`" in ln[fm_line.end():]:
                    out.append(ln)
                    continue
                in_fence, fence_char, fence_len = True, tok[0], len(tok)
                out.append("")
                continue
            if tok[0] == fence_char and len(tok) >= fence_len and not ln[fm_line.end():].strip(" \t"):
                in_fence = False
                out.append("")
                continue
        out.append("" if in_fence else ln)
    return "\n".join(out)


def _normalize_text(text: str) -> tuple[str, str]:
    """Return (normalized_text, markdown_stripped_text) after linebreak, NFKC, invisible, tilde, and punctuation folding."""
    norm = unicodedata.normalize("NFKC", _LINEBREAK_RE.sub("\n", text))
    norm = "".join(
        ch for ch in norm
        if ch in ("\n", "\t") or (unicodedata.category(ch) not in ("Cc", "Cf", "Cs", "Mn", "Me", "Mc") and ch not in _FILLER_INVIS)
    )
    norm = _ELLIPSIS_RE.sub("..", norm.translate(_PUNCT_TRANS))
    norm = _TILDE_RANGE_RE.sub("-", norm)
    return norm, _strip_md(norm)


def _parse_layer_int(raw: str, errs: list[str]) -> int | None:
    if len(raw) > 9:
        errs.append(f"LAYER: Invalid oversized layer ID #{raw[:16]}...")
        return None
    if len(raw) > 1 and raw.startswith("0"):
        errs.append(f"LAYER: Invalid zero-padded layer ID #{raw}")
    return int(raw)


def _extract_layer_ids(clean_clause: str, *, inherited_active: bool = False) -> tuple[list[int], list[str]]:
    """Extract single layer IDs, lists, and bounded ranges from single-pass layer-expression spans."""
    ids: list[int] = []
    errs: list[str] = []
    for m in _MALFORMED_TILDE_SPAN_RE.finditer(clean_clause):
        errs.append(f"LAYER: Malformed layer token #{m.group(1)}")
    clean_clause = _TILDE_SPLIT_MULTI_RE.sub(" ", clean_clause)
    seen_malformed: set[str] = set()
    for m in (*_MALFORMED_HASH_RE.finditer(clean_clause), *_MALFORMED_SPAN_SUFFIX_RE.finditer(clean_clause)):
        tok = m.group(1)
        if tok not in seen_malformed:
            seen_malformed.add(tok)
            errs.append(f"LAYER: Malformed layer token #{tok}")
    local_cap_emitted = False

    def _emit_cap() -> None:
        nonlocal local_cap_emitted
        if not local_cap_emitted:
            local_cap_emitted = True
            errs.append(f"LAYER: Exceeded maximum {_MAX_EXPANDED_IDS} expanded layer IDs")

    def _collect_span_text(span_text: str) -> None:
        for item in _SPAN_SPLIT_RE.split(span_text.strip()):
            item = item.strip()
            if not item:
                continue
            rm = _RANGE_ITEM_RE.match(item)
            if rm:
                start = _parse_layer_int(rm.group(1), errs)
                end = _parse_layer_int(rm.group(2), errs)
                if start is None or end is None:
                    continue
                if start > end or end - start > 200:
                    errs.append(f"LAYER: Invalid range #{start}..#{end}")
                elif len(ids) + (end - start + 1) > _MAX_EXPANDED_IDS:
                    _emit_cap()
                    return
                else:
                    ids.extend(range(start, end + 1))
            elif item.isdigit():
                val = _parse_layer_int(item, errs)
                if val is None:
                    continue
                if len(ids) >= _MAX_EXPANDED_IDS:
                    _emit_cap()
                    return
                ids.append(val)

    def _collect_span(m: re.Match[str]) -> str:
        _collect_span_text(m.group(1))
        return " "

    rest = LAYER_SPAN_RE.sub(_collect_span, clean_clause)
    if inherited_active:
        while rest.strip():
            du = _LEADING_DEC_UNIT_RE.match(rest)
            if du:
                rest = rest[du.end():]
                sep_m = _BARE_SEP_RE.match(rest)
                if sep_m:
                    rest = rest[sep_m.end():]
                    continue
                break
            mb = _LEADING_BARE_MALFORMED_RE.match(rest)
            if mb:
                tok = mb.group(1)
                if _UNIT_TOKEN_RE.match(tok):
                    rest = rest[mb.end():]
                    sep_m = _BARE_SEP_RE.match(rest)
                    if sep_m:
                        rest = rest[sep_m.end():]
                        continue
                    break
                if tok not in seen_malformed:
                    seen_malformed.add(tok)
                    errs.append(f"LAYER: Malformed layer token #{tok}")
                break
            lm = _LEADING_BARE_SPAN_RE.match(rest)
            if not lm:
                break
            um = _LEADING_UNIT_RE.match(rest[lm.end():])
            if um:
                rest = rest[lm.end() + um.end():]
            else:
                _collect_span_text(lm.group(1))
                rest = rest[lm.end():]
            sep_m = _BARE_SEP_RE.match(rest)
            if sep_m:
                rest = rest[sep_m.end():]
                continue
            break
    bm = _BULLET_LAYER_RE.match(rest)
    if bm:
        val = _parse_layer_int(bm.group(1), errs)
        if val is not None:
            if len(ids) >= _MAX_EXPANDED_IDS:
                _emit_cap()
            else:
                ids.append(val)
    return ids, errs


def _sentence_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    s_start, s_end = 0, len(text)
    for dm in _SENTENCE_DELIM_RE.finditer(text):
        if dm.end() <= start:
            s_start = dm.end()
        elif dm.start() >= end:
            s_end = dm.start()
            break
    return s_start, s_end


def _budget_match_excluded(text: str, start: int, end: int) -> bool:
    """Return True if owning comma segment hits BUDGET_EXCL_RE or next comma segment starts with negation/floor."""
    s_start, s_end = _sentence_bounds(text, start, end)
    sentence = text[s_start:s_end]
    rel_s, rel_e = start - s_start, end - s_start
    c_left = sentence.rfind(",", 0, rel_s) + 1
    c_right_idx = sentence.find(",", rel_e)
    own_seg = sentence[c_left:(len(sentence) if c_right_idx == -1 else c_right_idx)]
    if BUDGET_EXCL_RE.search(own_seg):
        return True
    if c_right_idx != -1:
        next_end_idx = sentence.find(",", c_right_idx + 1)
        next_seg = sentence[c_right_idx + 1:(len(sentence) if next_end_idx == -1 else next_end_idx)]
        if _TRAILING_BUDGET_NEG_RE.match(next_seg):
            return True
    return False


def _has_valid_frametime(text: str) -> bool:
    """Return True if text states an affirmative runtime ms/fps budget (excluding delays/floors/failures)."""
    for m in FRAMETIME_RE.finditer(text):
        if _budget_match_excluded(text, m.start(), m.end()):
            continue
        ls, le = text.rfind("\n", 0, m.start()) + 1, text.find("\n", m.end())
        line_end = len(text) if le == -1 else le
        on_hard = bool(HARD_BUDGETS_LINE_RE.search(text[ls:line_end]))
        val, unit = float(m.group(1)), m.group(2).lower()
        if unit == "ms" and (0.1 <= val <= 33.4 or (on_hard and 33.4 < val <= 50.0)):
            return True
        if unit == "fps" and (30.0 <= val <= 1000.0 or (on_hard and 20.0 <= val < 30.0)):
            return True
    return False


def _has_valid_vram(text: str) -> bool:
    """Return True if text states a bounded VRAM/GPU memory ceiling (64..131072 MB/MiB or 0.0625..128 GB/GiB)."""
    for m in VRAM_RE.finditer(text):
        if _budget_match_excluded(text, m.start(), m.end()):
            continue
        val = float(m.group(1) or m.group(3))
        unit = (m.group(2) or m.group(4)).upper()
        if unit in ("MB", "MIB") and 64.0 <= val <= 131072.0:
            return True
        if unit in ("GB", "GIB") and 0.0625 <= val <= 128.0:
            return True
    return False


def _pipe_id(name: str) -> str:
    low = name.lower()
    if low.startswith("clustered"):
        return "clustered"
    return "visbuf" if "visibility" in low else "deferred"


def _pipe_mentions(clause: str) -> set[str]:
    return {
        k
        for k, rx in (("clustered", CLUSTERED_RE), ("deferred", DEFERRED_RE), ("visbuf", VISBUF_RE))
        if rx.search(clause)
    }


def _has_pipe_coact(clause: str) -> bool:
    if PIPE_COACT_RE.search(clause):
        return True
    for m in _BOTH_PRONOUN_COACT_RE.finditer(clause):
        if _NONPIPE_PAIR_BEFORE_BOTH_RE.search(clause[:m.start()]):
            continue
        return True
    return False


def _pipe_selection_valid(pc: list[str]) -> bool:
    """Return True iff >=2 mentioned #86 pipelines resolve cleanly to exactly 1 active pipeline."""
    for c in pc:
        if PIPE_CLAUSE_NEG_RE.search(c) and PIPE_CHOICE_KW_RE.search(c):
            return False
        if PIPE_COND_EXCL_RE.search(c) and PIPE_EXCL_WORD_RE.search(c):
            return False

    effective_active: set[str] = set()
    explicitly_excluded: set[str] = set()
    for c in pc:
        c_mentioned = _pipe_mentions(c)
        clause_disabled: set[str] = set()
        for m in PIPE_EXCLUDED_RE.finditer(c):
            cut = max(c.rfind(",", 0, m.start()), c.rfind("(", 0, m.start()))
            if not PIPE_EXCL_NEG_BEFORE_RE.search(c[cut + 1:m.start()]):
                pid = _pipe_id(m.group(1))
                clause_disabled.add(pid)
                explicitly_excluded.add(pid)

        clause_rejected: set[str] = set()
        instead_rejected: set[str] = set()
        if len(c_mentioned) >= 2 and (_has_pipe_coact(c) or PIPE_COACT_REM_RE.search(PIPE_INSTEAD_RE.sub(" ", c))):
            return False
        for m in PIPE_INSTEAD_RE.finditer(c):
            a_id, b_id = _pipe_id(m.group(1)), _pipe_id(m.group(2))
            clause_rejected.add(b_id)
            instead_rejected.add(b_id)
            explicitly_excluded.add(b_id)
            effective_active.add(a_id)
        if instead_rejected:
            rem = PIPE_EXCLUDED_RE.sub(" ", PIPE_INSTEAD_RE.sub(" ", c))
            if _pipe_mentions(rem) & instead_rejected:
                return False
        for m in PIPE_SINGLE_CHOICE_RE.finditer(c):
            chosen_id = _pipe_id(m.group(1) or m.group(2))
            if len(c_mentioned) >= 2:
                other_ids = c_mentioned - {chosen_id}
                if not PIPE_CONTRAST_RE.search(c) and not (other_ids <= (clause_disabled | instead_rejected)):
                    return False
            effective_active.add(chosen_id)
            for other_id in c_mentioned:
                if other_id != chosen_id:
                    clause_rejected.add(other_id)
                    explicitly_excluded.add(other_id)

        for pid in c_mentioned:
            if pid not in clause_disabled and pid not in clause_rejected:
                effective_active.add(pid)

    return len(effective_active) == 1 and not (effective_active & explicitly_excluded)


def _parse_image_skip_ids(router_text: str) -> set[int] | None:
    m = IMAGE_SKIP_LINE_RE.search(router_text)
    if not m:
        return None
    out: set[int] = set()
    for tok in m.group(1).split(","):
        cleaned = re.sub(r"[^0-9\-\u2013]", "", tok)
        if not cleaned:
            continue
        parts = re.split(r"[-\u2013]", cleaned)
        if len(parts) == 2 and parts[0] and parts[1]:
            out.update(range(int(parts[0]), int(parts[1]) + 1))
        elif len(parts) == 1 and parts[0]:
            out.add(int(parts[0]))
    return out


def check_self(skill_dir: Path) -> list[str]:
    """Validate modular 176-layer skill, byte caps, frontmatter, vetoes, and reference parity."""
    errs: list[str] = []
    skill_md, refs, learnings = skill_dir / "SKILL.md", skill_dir / "references", skill_dir / "learnings.md"
    rubric = refs / "rubric.md"
    if refs.is_dir():
        allowed_refs = {"rubric.md", *MODULAR_REFS}
        for entry in sorted(refs.iterdir()):
            if entry.name == "graphics-architecture-98.md":
                errs.append("LEGACY: Remove references/graphics-architecture-98.md")
            elif entry.name not in allowed_refs:
                errs.append(f"ORPHAN: Unexpected file references/{entry.name}")
    for req in (skill_md, rubric, learnings, *(refs / n for n in MODULAR_REFS)):
        if not req.is_file():
            errs.append(f"MISSING: {req.name}")
    if errs:
        return errs
    try:
        sb, rb, lb = skill_md.read_bytes(), rubric.read_bytes(), learnings.read_bytes()
        if len(sb) > 4000:
            errs.append(f"BUDGET: SKILL.md is {len(sb)} B (max 4000 B)")
        if len(rb) > MAX_AUX_BYTES:
            errs.append(f"BUDGET: references/rubric.md is {len(rb)} B (max {MAX_AUX_BYTES} B)")
        if len(lb) > MAX_AUX_BYTES:
            errs.append(f"BUDGET: learnings.md is {len(lb)} B (max {MAX_AUX_BYTES} B)")
        st, rt, lt = sb.decode("utf-8-sig"), rb.decode("utf-8-sig"), lb.decode("utf-8-sig")
        rtxt = {}
        for n in MODULAR_REFS:
            mb = (refs / n).read_bytes()
            if len(mb) > MAX_REF_BYTES:
                errs.append(f"BUDGET: references/{n} is {len(mb)} B (max {MAX_REF_BYTES} B)")
            rtxt[n] = mb.decode("utf-8-sig")
    except (UnicodeDecodeError, OSError) as exc:
        return [f"ENCODING: {exc}"]

    fm = FM_RE.match(st)
    if not fm or not COMPILED_DOMAIN_RE.search(fm.group(1)) or not NOT_WHEN_RE.search(fm.group(1)):
        errs.append("FRONTMATTER: Missing compiled_domain: true or NOT_WHEN:")
    if ">= 8.5" not in st or ">8.5" in st or "> 8.5" in st:
        errs.append("GATE: SKILL.md must use '>= 8.5' without '>8.5'")
    if ">= 8.5" not in rt or ">8.5" in rt or "> 8.5" in rt:
        errs.append("GATE: references/rubric.md must use '>= 8.5' without '>8.5'")

    for rel, content in (("SKILL.md", st), ("learnings.md", lt), ("references/rubric.md", rt), *((f"references/{n}", rtxt[n]) for n in MODULAR_REFS)):
        for tok in BANNED_SKILL_TOKENS:
            if tok in content:
                if tok in (">8.5", "> 8.5") and rel in ("SKILL.md", "references/rubric.md"):
                    continue
                errs.append(f"STALE: Banned token {tok!r} in {rel}")

    for mk in (
        "Phase 0", "Phase 0A", "Phase 1", "Phase 2", "Phase 3", "Phase 4", "Phase 5",
        "3 concrete", "Plain-Language", "+3",
        "Hard-Surface & Hero Asset Craft Gate",
        "Browser WebGL2 vs. WebGPU vs. Offline Path-Traced Film Honesty Gate",
        "Zero-Blank-Canvas",
    ):
        if mk not in rtxt[MODULAR_REFS[0]]:
            errs.append(f"REFERENCE: Missing '{mk}' in {MODULAR_REFS[0]}")
    parsed_img_skip = _parse_image_skip_ids(rtxt[MODULAR_REFS[0]])
    if parsed_img_skip is None:
        errs.append(f"REFERENCE: Missing IMAGE_RENDER skip list in {MODULAR_REFS[0]}")
    elif parsed_img_skip != IMAGE_FORBIDDEN_LAYERS:
        errs.append(
            f"REFERENCE: IMAGE_RENDER skip drift in {MODULAR_REFS[0]} "
            f"(missing={sorted(IMAGE_FORBIDDEN_LAYERS - parsed_img_skip)}, "
            f"extra={sorted(parsed_img_skip - IMAGE_FORBIDDEN_LAYERS)})"
        )

    all_nums: list[int] = []
    for mod, grps in MODULE_GROUPS.items():
        for dom, _ in grps:
            if dom not in rtxt[mod]:
                errs.append(f"REFERENCE: Missing '{dom}' in {mod}")
        found, exp = [int(m.group(1)) for m in LAYER_NUM_RE.finditer(rtxt[mod])], [n for _, s in grps for n in s]
        if found != exp:
            missing = sorted(set(exp) - set(found))
            extra = sorted(set(found) - set(exp))
            dups = sorted({n for n in found if found.count(n) > 1})
            errs.append(f"LAYERS: {mod} expected {len(exp)}, got {len(found)} (missing={missing}, extra={extra}, dups={dups})")
        all_nums.extend(found)
    expected_all = set(range(1, TOTAL_LAYERS + 1))
    if len(all_nums) != TOTAL_LAYERS or set(all_nums) != expected_all:
        errs.append(
            f"LAYERS: Global layer mismatch (count={len(all_nums)}, "
            f"missing={sorted(expected_all - set(all_nums))}, extra={sorted(set(all_nums) - expected_all)})"
        )
    if not rt.strip():
        errs.append("EMPTY: references/rubric.md is empty")
    else:
        for v in (
            "Missing Phase 0",
            "PBR + NPR",
            "AI-slop buzzwords",
            "Phase 5 Anti-Slop",
            "Primitive-Geometry / Plastic-Toy Veto",
            "Browser-Path-Tracing Overclaim Veto",
            "Unmounted-Asset / Blank-Canvas Veto",
            "Skipped-Discovery / Missing-Module Veto",
            "Security & Supply-Chain Veto",
        ):
            if v not in rt:
                errs.append(f"RUBRIC: Missing veto '{v}'")
        if "01..06" not in rt or "01..05" in rt:
            errs.append("RUBRIC: references/rubric.md must reference 01..06 without stale 01..05")
        weights = [int(m.group(1)) for m in RUBRIC_WEIGHT_RE.finditer(rt)]
        if not weights or sum(weights) != 100:
            errs.append(f"RUBRIC: Criterion weights must sum to 100% (got {sum(weights)}%)")
    if not lt.startswith("#schema:"):
        errs.append("SCHEMA: learnings.md must start with #schema:")
    if "00..06" not in lt or "00..05" in lt:
        errs.append("SCHEMA: learnings.md must reference '00..06' without stale '00..05'")
    for idx, row in enumerate(lt.splitlines(), 1):
        if row.strip() and len(row.split("|")) != 4:
            errs.append(f"SCHEMA: learnings.md line {idx} must have 4 pipe-separated columns")
    return errs


def _has_unnegated_prohibition(pre: str, allow_craft: bool = False) -> bool:
    """Return True iff pre ends with a prohibition not cancelled by an earlier negation in pre."""
    m = (CRAFT_PROHIBIT_RE.search(pre) or COMPOUND_CRAFT_OR_RE.search(pre)) if allow_craft else SLOP_PROHIBIT_RE.search(pre)
    return bool(m and not _OUTER_NEG_RE.search(pre[:m.start()]))


def _has_clean_p5_affirm(p5_body: str) -> bool:
    """Return True iff an affirmative Phase 5 token sits in a [,;.\\n] sub-clause with zero negations."""
    for m in PHASE5_AFFIRM_RE.finditer(p5_body):
        left = max(p5_body.rfind(d, 0, m.start()) for d in (",", ";", ".", "\n")) + 1
        stops = [p for p in (p5_body.find(d, m.end()) for d in (",", ";", ".", "\n")) if p != -1]
        right = min(stops) if stops else len(p5_body)
        if not _PHASE5_CLAUSE_NEG_RE.search(p5_body[left:right]):
            return True
    return False


def verify_spec(text: str) -> list[str]:
    """Validate spec against Phase 0-5, 176 layers, and conflict rules."""
    errs: list[str] = []
    norm, _ = _normalize_text(text)
    masked_norm = _strip_fenced_blocks(norm)
    stripped = _strip_md(masked_norm)
    mm, ms = MEDIUM_RE.search(stripped), STYLE_RE.search(stripped)
    if not mm:
        errs.append("PHASE0: Missing TARGET_MEDIUM")
    if not ms:
        errs.append("PHASE0: Missing ART_DIRECTION")
    style, med = (ms.group(1) if ms else ""), (mm.group(1) if mm else "")
    if "70/30" not in stripped:
        errs.append("BUDGET: Missing 70/30 Rest-to-Detail budget")
    if med in RUNTIME_MEDIA:
        if not _has_valid_frametime(stripped):
            errs.append("BUDGET: Runtime target needs valid frametime (<= 33.4 ms or >= 30 fps; <= 50 ms / >= 20 fps on HARD_BUDGETS)")
        if not _has_valid_vram(stripped):
            errs.append("BUDGET: Runtime target needs bounded VRAM or memory budget (64..131072 MB/MiB or 0.0625..128 GB/GiB)")

    p5 = PHASE5_HDR_RE.search(stripped)
    p5_line_idx = stripped[:p5.start()].count("\n") if p5 else None

    active: list[str] = []
    active_lids: set[int] = set()
    current_tag: str | None = None
    seen_p5_tag = False
    total_lids = 0
    cap_err_emitted = False
    for line_idx, norm_ln in enumerate(masked_norm.splitlines()):
        clean_no_tilde_ln = _MD_STRIP_NO_TILDE_RE.sub("", norm_ln)
        if not clean_no_tilde_ln.strip() or HEADING_RE.match(norm_ln):
            current_tag = None
            continue
        if NEW_BULLET_RE.match(norm_ln):
            current_tag = None
        for seg in (x.strip() for x in CLAUSE_SPLIT_RE.split(clean_no_tilde_ln)):
            if not seg:
                continue
            m_tag = TAG_RE.search(seg)
            if m_tag:
                current_tag = m_tag.group(0).upper()
            if current_tag is None:
                continue
            if p5_line_idx is not None and line_idx >= p5_line_idx and not seen_p5_tag:
                seen_p5_tag = True
                errs.append("PHASE5: Layer selection tags forbidden inside or after Phase 5")
            lids, range_errs = _extract_layer_ids(HEX_COLOR_RE.sub("", seg), inherited_active=(m_tag is None))
            errs.extend(range_errs)
            if total_lids + len(lids) > _MAX_EXPANDED_IDS:
                if not cap_err_emitted:
                    cap_err_emitted = True
                    errs.append(f"LAYER: Exceeded maximum {_MAX_EXPANDED_IDS} expanded layer IDs per spec")
                lids = lids[:max(0, _MAX_EXPANDED_IDS - total_lids)]
            total_lids += len(lids)
            for lid in lids:
                if not 1 <= lid <= TOTAL_LAYERS:
                    errs.append(f"LAYER: Invalid ID #{lid} outside 1..{TOTAL_LAYERS}")
            if current_tag in ("[APPLY]", "[ADAPT]"):
                active.append(_TILDE_SPLIT_MULTI_RE.sub(" ", seg))
                active_lids.update(lid for lid in lids if 1 <= lid <= TOTAL_LAYERS)
    if not active:
        errs.append("PHASE2: Missing [APPLY] or [ADAPT] clause")

    hybrid_negated = any(
        HYBRID_NON_RE.search(c) or (HYBRID_WORD_RE.search(c) and CLAUSE_NEG_RE.search(re.sub(r"[ \t]+", " ", c)))
        for c in active
    )
    has_hybrid = (not hybrid_negated) and any(
        (PBR_RE.search(c) or NPR_RE.search(c)) and HYBRID_POS_RE.search(c)
        for c in active
    )
    has_pbr = bool(active_lids & {5, 50, 51, 103}) or any(PBR_RE.search(c) for c in active)
    has_npr = bool(active_lids & {3, 43, 44, 45}) or any(NPR_RE.search(c) for c in active)
    if has_pbr and has_npr and not has_hybrid:
        errs.append("CONFLICT: Active PBR and NPR without explicit hybrid")

    split_negated = any(
        SPLIT_NON_RE.search(c) or (SPLIT_WORD_RE.search(c) and CLAUSE_NEG_RE.search(re.sub(r"[ \t]+", " ", c)))
        for c in active
    )
    has_split = (not split_negated) and any(
        (DYN_GI_RE.search(c) or BAKE_RE.search(c)) and SPLIT_POS_RE.search(c)
        for c in active
    )
    has_gi = bool(active_lids & {59, 60, 108}) or any(DYN_GI_RE.search(c) for c in active)
    if has_gi and any(BAKE_RE.search(c) for c in active) and not has_split:
        errs.append("CONFLICT: Dynamic GI and Static Light Baking without explicit split")

    if med == "IMAGE_RENDER":
        for lid in sorted(active_lids & IMAGE_FORBIDDEN_LAYERS):
            errs.append(f"MEDIUM: Runtime layer #{lid} forbidden in IMAGE_RENDER")

    pc = [c for c in active if CLUSTERED_RE.search(c) or DEFERRED_RE.search(c) or VISBUF_RE.search(c)]
    if pc and not _pipe_selection_valid(pc):
        errs.append("CONFLICT: Simultaneous #86 shading pipelines without exclusive selection")

    joined = re.sub(r"\n(?!\s*(?:$|[#>*+-]|\d+\.))", " ", stripped)
    seen_slop: set[str] = set()
    for scan_txt, label_prefix in ((stripped, "line"), (joined, "paragraph")):
        for idx, ln in enumerate(scan_txt.splitlines(), 1):
            for cl in CLAUSE_DELIM_RE.split(ln):
                for m in SLOP_RE.finditer(cl):
                    if not _has_unnegated_prohibition(cl[:m.start()], allow_craft=False):
                        key = f"SLOP:{m.group(0).lower()}"
                        if label_prefix == "line" or key not in seen_slop:
                            seen_slop.add(key)
                            errs.append(f"SLOP: Prescriptive buzzword on {label_prefix} {idx}")
                if style == "PHOTOREAL_PBR":
                    for m in CRAFT_SLOP_RE.finditer(cl):
                        if not _has_unnegated_prohibition(cl[:m.start()], allow_craft=True):
                            key = f"CRAFT:{m.group(0).lower()}"
                            if label_prefix == "line" or key not in seen_slop:
                                seen_slop.add(key)
                                errs.append(f"CRAFT: Plastic-toy shortcut on {label_prefix} {idx}")

    if not p5 or PHASE5_NEG_HDR_RE.search(p5.group(0)):
        errs.append("PHASE5: Missing or negated Phase 5 Anti-Slop heading")
    else:
        nxt = re.search(rf"^#{{1,{len(p5.group(1))}}}\s+", stripped[p5.end():], M)
        p5_body = re.sub(r"[ \t]+", " ", (stripped[p5.end():p5.end() + nxt.start()] if nxt else stripped[p5.end():]).lower())
        for cond, msg in (
            (bool(PHASE5_BAD_BODY_RE.search(p5_body)), "PHASE5: Skipped or unverified check in Phase 5 body"),
            (not _has_clean_p5_affirm(p5_body), "PHASE5: Missing affirmative verification status in Phase 5 body"),
            ("70/30" not in p5_body and "grayscale" not in p5_body, "PHASE5: Missing grayscale or 70/30 check"),
            ("conflict" not in p5_body, "PHASE5: Missing conflict verification"),
            ("budget" not in p5_body, "PHASE5: Missing budget verification"),
            (style == "PHOTOREAL_PBR" and not re.search(r"\b(?:craft|plastic[- ]toy|micro-detail|roughness\s+breakup|ibl)\b", p5_body), "PHASE5: Missing asset craft check"),
        ):
            if cond:
                errs.append(msg)
    return errs


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--self-check"]:
        issues, label = check_self(Path(__file__).resolve().parents[1]), "self-check"
    elif args == ["--stdin"]:
        try:
            if hasattr(sys.stdin, "buffer"):
                raw_bytes = sys.stdin.buffer.read(_MAX_STDIN_BYTES + 1)
                if len(raw_bytes) > _MAX_STDIN_BYTES:
                    print(f"ERROR: stdin exceeds {_MAX_STDIN_BYTES} B limit", file=sys.stderr)
                    return 2
                raw_in = raw_bytes.decode("utf-8-sig", errors="strict")
            else:
                raw_in = sys.stdin.read(_MAX_STDIN_BYTES + 1)
                if len(raw_in.encode("utf-8")) > _MAX_STDIN_BYTES:
                    print(f"ERROR: stdin exceeds {_MAX_STDIN_BYTES} B limit", file=sys.stderr)
                    return 2
            issues, label = verify_spec(raw_in), "stdin"
        except (UnicodeDecodeError, OSError, ValueError) as exc:
            print(f"ERROR: stdin ({exc})", file=sys.stderr)
            return 2
    elif len(args) == 1 and not args[0].startswith("-"):
        t = Path(args[0])
        if not t.is_file():
            print(f"ERROR: File not found: {t}", file=sys.stderr)
            return 2
        try:
            issues, label = verify_spec(t.read_text(encoding="utf-8-sig")), t.name
        except (UnicodeDecodeError, OSError) as exc:
            print(f"ERROR: {t} ({exc})", file=sys.stderr)
            return 2
    else:
        print("Usage: verify.py --self-check | --stdin | <spec.md>", file=sys.stderr)
        return 2
    for issue in issues:
        print(f"FAIL: {issue}", file=sys.stderr)
    if issues:
        return 1
    print(f"PASS: {label} verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

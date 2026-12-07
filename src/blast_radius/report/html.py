"""The self-contained HTML page: a headline, key figures, and one map of every path
from agent to data, with a details drawer and the fixes to make first.

Every string that comes from metadata is untrusted. Python escapes all text it
writes into the page, including the drawer's content, which it writes into
``<template>`` elements; the script only clones those, toggles classes and
attributes, and never builds HTML from strings. Positions come from
``report["map"]`` (computed in Python) and are written as rules in the page's own
style sheet, because the Content-Security-Policy allows only this page's script and
style, by hash: no inline style attributes, no connections, nothing from outside.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import html
import json
import re

from blast_radius.common import Json

# Control and bidirectional-override characters could disguise what a label says.
_HIDDEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")

# Operation glyphs on a 16 x 16 grid: paths are stroked; the eye's pupil (class
# "pupil") is filled. The legend and the map style them with the same rules.
ICONS = {
    "R": '<path d="M1.5 8s2.4-4.5 6.5-4.5S14.5 8 14.5 8s-2.4 4.5-6.5 4.5S1.5 8 1.5 8z"/><circle class="pupil" cx="8" cy="8" r="1.9"/>',
    "C": '<path d="M8 3v10M3 8h10"/>',
    "U": '<path d="M3 13l1-3.6L10.4 3 13 5.6 6.6 12z"/>',
    "D": '<path d="M3 4.5h10M6 4.5V3h4v1.5M4.5 4.5l.7 8.5h5.6l.7-8.5"/>',
    "send": '<path d="M6 3h7v7M13 3L5 11M3 7v6h6"/>',
}
OP_NAMES = {"R": "Read", "C": "Create", "U": "Edit", "D": "Delete", "send": "Send out"}
PERMISSION_LABEL = "Agent user’s permission on "


def _e(value: object) -> str:
    return html.escape(_HIDDEN.sub("�", str(value)), quote=True)


def embed_json(value: object) -> str:
    """JSON that is safe inside a script element: no ``<``, ``>`` or ``&`` survives."""
    text = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _hash(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode(
        "ascii"
    )


def _px(value: float) -> str:
    return f"{value:g}px"


_CSS = """
:root{color-scheme:light;
--bg:#FAFAFB;--surface:#FFFFFF;--box:#FFFFFF;--border:#E6E6E9;--rule:#EDEDF0;--chip:#F2F2F4;
--text:#111113;--text2:#5C5C63;--text3:#6E6E76;--num:#8B8B93;
--red:#E5484D;--red-text:#C62A2F;--red-bg:rgba(229,72,77,0.10);
--orange:#E8590C;--orange-text:#B54708;--orange-bg:rgba(247,107,21,0.10);
--blue:#3E63DD;--blue-text:#3451B2;--blue-bg:rgba(62,99,221,0.09);
--green-text:#3451B2;--green-bg:rgba(62,99,221,0.09);
--grey-text:#5C5C63;--grey-bg:#F2F2F4;--pos:#8B8B93;--struct:#8B8B93;--ok:#46A758;
--sel:#111113;--on-bg:#111113;--on-fg:#FFFFFF;--on-sub:#C8C8CE;--off-sub:#6E6E76;
--av-dark-bg:#111113;--av-dark-fg:#FFFFFF;--av-bg:#E9E9EC;--av-fg:#111113;--av-blue:#3451B2;
--shadow:0 1px 2px rgba(17,17,19,0.05);--card-shadow:0 1px 2px rgba(17,17,19,0.04);
--drawer-shadow:-16px 0 32px rgba(17,17,19,0.10);--radius:8px;--nofix-bg:rgba(62,99,221,0.14);--nofix:#3451B2;--focus:#3E63DD}
html[data-theme=dark]{color-scheme:dark;
--bg:#1C2127;--surface:#252A31;--box:#2F343C;--border:#404854;--rule:#383E47;--chip:#383E47;
--text:#F6F7F9;--text2:#ABB3BF;--text3:#9AA4B2;--num:#8F99A8;
--red:#E76A6E;--red-text:#FA999C;--red-bg:rgba(231,106,110,0.16);
--orange:#EC9A3C;--orange-text:#FBB360;--orange-bg:rgba(236,154,60,0.16);
--blue:#4C90F0;--blue-text:#8ABBFF;--blue-bg:rgba(76,144,240,0.16);
--green-text:#72CA9B;--green-bg:rgba(50,164,103,0.16);
--grey-text:#ABB3BF;--grey-bg:rgba(171,179,191,0.12);--pos:#8F99A8;--struct:#738091;--ok:#72CA9B;
--sel:#8ABBFF;--on-bg:#F6F7F9;--on-fg:#1C2127;--on-sub:#5F6B7C;--off-sub:#8F99A8;
--av-dark-bg:#F6F7F9;--av-dark-fg:#1C2127;--av-bg:#383E47;--av-fg:#F6F7F9;--av-blue:#8ABBFF;
--shadow:none;--card-shadow:0 1px 2px rgba(0,0,0,0.3);--drawer-shadow:-16px 0 32px rgba(0,0,0,0.45);
--radius:3px;--nofix-bg:rgba(50,164,103,0.14);--nofix:#72CA9B;--focus:#8ABBFF}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font-family:Geist,Inter,system-ui,-apple-system,"Segoe UI",sans-serif;font-size:14px;line-height:20px;font-variant-numeric:tabular-nums}
button{font:inherit;color:inherit;cursor:pointer}
button:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.top{background:var(--surface);border-bottom:1px solid var(--border)}
.top .bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 24px;max-width:1376px;margin:0 auto;padding:14px 32px}
.brand{display:flex;align-items:center;gap:10px}
.brand .logo circle{stroke:var(--red)}.brand .logo .core{fill:var(--red)}
.brand .name{font-size:16px;font-weight:700;letter-spacing:-0.01em}
.brand .for{font-size:13px;color:var(--text3)}
.scanned{display:inline-flex;align-items:center;gap:8px;padding:4px 10px;border-radius:6px;background:var(--chip);font-size:13px}
.scanned .dot{width:8px;height:8px;border-radius:4px;background:var(--ok)}
.top .actions{margin-left:auto;display:flex;gap:8px}
.btn{display:inline-flex;align-items:center;gap:8px;min-height:36px;padding:6px 14px;border-radius:8px;border:1px solid var(--border);background:var(--surface);font-size:13px}
.btn.primary{border-color:var(--on-bg);background:var(--on-bg);color:var(--on-fg)}
.btn svg{fill:none;stroke:var(--text2);stroke-width:1.6}
main{max-width:1376px;margin:0 auto;padding:36px 32px 64px}
.eyebrow{margin:0;font-size:12px;line-height:16px;font-weight:600;letter-spacing:0.08em;color:var(--red-text)}
h1{margin:10px 0 0;max-width:980px;font-size:40px;line-height:46px;font-weight:600;letter-spacing:-0.03em}
.lede{margin:10px 0 0;max-width:980px;font-size:17px;line-height:24px;color:var(--text2)}
.figures{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:20px;margin:28px 0 0;padding:0;list-style:none}
.figures .v{font-size:28px;line-height:34px;font-weight:600;letter-spacing:-0.02em}
.figures .v.alert{color:var(--red-text)}
.figures .l{margin-top:2px;font-size:13px;line-height:18px;color:var(--text2)}
.modebar{margin-top:20px}
.modebar .cap{margin:0 0 8px;font-size:13px;line-height:18px;font-weight:600;color:var(--text2)}
.modebar .bar{display:flex;gap:2px;border-radius:5px;overflow:hidden}
.modebar .bar span{height:10px}
.sw-sys{background:var(--red)}.sw-unv{background:var(--orange)}.sw-usr{background:var(--blue)}.sw-pos{background:var(--pos)}
.key{display:flex;flex-wrap:wrap;gap:8px 20px;margin-top:10px;font-size:13px;line-height:18px;color:var(--text2)}
.key span.k{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.key .sq{width:10px;height:10px;border-radius:2px}
.key b{color:var(--text)}
.map-card{margin-top:36px;background:var(--surface);border:1px solid var(--border);border-radius:16px;box-shadow:var(--card-shadow);overflow:hidden}
.map-head{display:flex;flex-wrap:wrap;align-items:flex-end;gap:12px 24px;padding:22px 24px 16px}
.map-head .intro{margin-right:auto;max-width:680px}
h2{margin:0;font-size:22px;line-height:28px;font-weight:600;letter-spacing:-0.015em}
.map-head p{margin:4px 0 0;font-size:13px;line-height:19px;color:var(--text2)}
.legend{display:flex;flex-direction:column;gap:8px;font-size:12px;line-height:16px;color:var(--text2)}
.legend .row{display:flex;flex-wrap:wrap;gap:6px 16px}
.legend .k{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.legend svg{flex:none;fill:none}
.legend .op{--glyph:var(--text2)}
:is(.legend,.lines .ic,.bops) .glyph path{fill:none;stroke:var(--glyph);stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:none}
:is(.legend,.lines .ic,.bops) .glyph .pupil{fill:var(--glyph);stroke:none}
.opk{min-height:44px;min-width:44px;margin:-14px 0;padding:0 8px;background:none;border:0;border-radius:8px;font:inherit;color:inherit;cursor:pointer}
.opk[aria-pressed=true]{background:var(--chip);color:var(--text)}
.opk:focus-visible{outline:2px solid var(--focus)}
.lk{stroke-width:2.5;stroke-linecap:round}
.lk.m-sys{stroke:var(--red)}.lk.m-unv{stroke:var(--orange)}.lk.m-usr{stroke:var(--blue)}.lk.m-pos{stroke:var(--pos);stroke-dasharray:4 3}
.toolbar{display:flex;flex-wrap:nowrap;align-items:center;gap:8px;padding:0 24px 16px}
.agents{display:flex;gap:6px;flex:none}
.toolbar .sep,.toolbar .show-label,.toolbar .chipbtn{flex:none;white-space:nowrap}
.map-only .eyebrow,.map-only h1,.map-only .lede,.map-only .figures,.map-only .modebar{display:none}
.map-only main{padding-top:16px}.map-only .map-card{margin-top:0}
.map-only .scroll{max-height:calc(100vh - 315px);overflow:auto}
.agent-btn{flex:none;display:inline-flex;align-items:center;gap:8px;min-height:44px;padding:6px 12px 6px 7px;border-radius:22px;border:1px solid var(--border);background:var(--surface);text-align:left}
.agent-btn.all{padding-left:14px}
.agent-btn[aria-pressed=true]{background:var(--on-bg);border-color:var(--on-bg);color:var(--on-fg)}
.agent-btn .t{display:block;font-size:13px;line-height:17px;font-weight:600;white-space:nowrap}
.agent-btn .s{display:block;font-size:11px;line-height:14px;color:var(--off-sub);white-space:nowrap}
.agent-btn[aria-pressed=true] .s{color:var(--on-sub)}
.av{display:inline-flex;align-items:center;justify-content:center;width:30px;height:22px;border-radius:11px;font-size:10px;font-weight:700;background:var(--av-bg);color:var(--av-fg);box-shadow:0 0 0 1px rgba(0,0,0,0.08)}
.av.dark{background:var(--av-dark-bg);color:var(--av-dark-fg)}.av.blue{color:var(--av-blue)}
.sep{width:1px;height:28px;margin:0 4px;background:var(--border)}
.show-label{font-size:12px;font-weight:600;color:var(--text3);margin-right:2px}
.chipbtn{min-height:36px;padding:6px 12px;border-radius:18px;border:1px solid var(--border);background:var(--surface);font-size:13px}
.chipbtn[aria-pressed=true]{background:var(--on-bg);border-color:var(--on-bg);color:var(--on-fg)}
.status .live{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
.status .live>span:not([hidden]){display:inline-flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
.status{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;min-height:40px;padding:6px 24px;border-top:1px solid var(--rule);font-size:13px;color:var(--text2)}
.status b{color:var(--text)}
.linkbtn{padding:4px 12px;border-radius:14px;border:1px solid var(--border);background:var(--surface);color:var(--blue-text);font-size:12px}
.mapwrap{position:relative;background:var(--bg);border-top:1px solid var(--rule);overflow:hidden}
.scroll{overflow-x:auto;padding:8px 8px 20px}
.canvas{position:relative;margin:0 auto}
.colhead{position:absolute;top:20px;font-size:11px;line-height:16px;letter-spacing:0.06em;font-weight:600;color:var(--text3)}
.lines{position:absolute;left:0;top:0;overflow:visible}
.lines path{fill:none;stroke-linecap:round;transition:opacity 140ms}
.lines .tr{stroke:var(--struct);stroke-width:1.5}
.lines .call{stroke:var(--struct);stroke-width:1.5;stroke-dasharray:3 3}
.lines .pc{stroke:var(--struct);stroke-width:1;stroke-dasharray:2 3}
.ln path{stroke-width:2}
.ln.m-sys path{stroke:var(--red)}.ln.m-unv path{stroke:var(--orange)}.ln.m-usr path{stroke:var(--blue)}
.ln.m-pos path{stroke:var(--pos);stroke-dasharray:5 4}
.ln{transition:opacity 140ms}
.lines .ic rect{fill:var(--bg);stroke-width:1}
.lines .ic{cursor:pointer;transition:opacity 140ms}.lines .ic:focus{outline:none}
.lines .ic:focus-visible rect,.lines .ic[aria-pressed=true] rect{stroke:var(--focus);stroke-width:2.5}
.ichit{fill:transparent;pointer-events:all;cursor:pointer}
.lines .ic.m-sys{--glyph:var(--red-text)}.lines .ic.m-sys rect{stroke:var(--red)}
.lines .ic.m-unv{--glyph:var(--orange-text)}.lines .ic.m-unv rect{stroke:var(--orange)}
.lines .ic.m-usr{--glyph:var(--blue-text)}.lines .ic.m-usr rect{stroke:var(--blue)}
.lines .ic.m-pos{--glyph:var(--text2)}.lines .ic.m-pos rect{stroke:var(--pos)}
.box .leaves.na{color:var(--text3)}
.bops{position:absolute;left:12px;bottom:8px;display:flex;gap:4px;--glyph:var(--text2)}
.bops svg{fill:none}
.canvas[hidden]{display:none}
.box.group{box-shadow:3px 3px 0 -1px var(--box),3px 3px 0 0 var(--border),var(--shadow)}
.box{position:absolute;background:var(--box);border:1px solid var(--border);border-radius:var(--radius);box-shadow:var(--shadow);transition:opacity 140ms,border-color 140ms;overflow:hidden}
.box.sel{border-color:var(--sel)}
.box .hit{position:absolute;inset:0;display:flex;align-items:center;width:100%;padding:7px 10px;text-align:left;background:none;border:0;border-radius:inherit;color:inherit}
.box .hit:focus-visible{outline-offset:-3px}
.info{position:absolute;top:0;right:0;display:flex;align-items:flex-start;justify-content:flex-end;width:44px;height:44px;padding:3px;border:0;background:none;color:var(--text3)}
.info .ic{display:inline-flex;align-items:center;justify-content:center;width:22px;height:22px;border-radius:6px}
.info:hover .ic,.info[aria-expanded=true] .ic{background:var(--chip);color:var(--text)}
.info:focus-visible{outline:none}.info:focus-visible .ic{outline:2px solid var(--focus)}
.info svg{fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round}
.box .in{display:block;min-width:0;width:100%}
.box .ln1,.box .ln3{display:block;font-size:11px;line-height:14px;color:var(--text2);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.box .ttl{display:block;font-size:13px;line-height:18px;font-weight:700;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.box.agent .ln3,.box.data .ln3{line-height:16px}
.box.agent .hit{padding:4px 10px}
.box .ln1,.box .ttl,.perm .hd{padding-right:22px}.box.agent .ttl{white-space:normal;line-height:16px;max-height:32px}
.box .leaves{display:block;font-size:10px;line-height:14px;font-weight:700;letter-spacing:0.06em;color:var(--red-text)}
.box.maybe{border-style:dashed;border-color:var(--pos);box-shadow:none}
.box .leaves.may{color:var(--grey-text)}
.dot-sys{color:var(--red)}.dot-unv{color:var(--orange)}.dot-usr{color:var(--blue)}.dot-pos{color:var(--pos)}
.perm{position:absolute;display:flex;align-items:center;padding:7px 10px;background:var(--box);border:1px solid var(--border);border-radius:var(--radius);transition:opacity 140ms;overflow:hidden}
.perm .hd{display:block;font-size:11px;line-height:16px;color:var(--text3);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.perm .in{flex:1;min-width:0}
.perm .row{display:block;font-size:12px;line-height:22px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.perm .row b{display:inline-block;width:56px;color:var(--text)}
.perm .note{display:block;margin-top:2px;font-size:12px;line-height:16px;color:var(--grey-text);white-space:normal}
.t-blue{color:var(--blue-text)}.t-orange{color:var(--orange-text)}.t-red{color:var(--red-text)}.t-grey{color:var(--grey-text)}
.dim{opacity:0.14}
.maybe{opacity:0.5}.ln.maybe path{stroke-dasharray:5 4}.box.maybe{border-style:dashed}
.drawer{position:fixed;z-index:30;top:16px;right:24px;width:400px;max-width:calc(100vw - 48px);max-height:calc(100vh - 32px);padding:20px 24px 32px;overflow-y:auto;background:var(--surface);border:1px solid var(--border);border-radius:12px;box-shadow:var(--drawer-shadow)}
.drawer[hidden]{display:none}
.drawer .head{display:flex;align-items:center;justify-content:space-between;gap:12px}
.drawer .kind{font-size:11px;line-height:16px;letter-spacing:0.06em;font-weight:600;color:var(--text3)}
.drawer .close{display:inline-flex;align-items:center;justify-content:center;width:44px;height:44px;margin:-10px -12px -10px 0;background:none;border:0;border-radius:8px}
.drawer .close svg{fill:none;stroke:var(--text2);stroke-width:1.6;stroke-linecap:round}
.drawer h2{margin:4px 0 2px;font-size:20px;line-height:28px;font-weight:700;letter-spacing:0}
.drawer .sub{margin:0;font-size:13px;line-height:18px;color:var(--text2)}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}
.chip{font-size:12px;line-height:16px;font-weight:600;padding:3px 8px;border-radius:8px}
.c-red{color:var(--red-text);background:var(--red-bg)}.c-orange{color:var(--orange-text);background:var(--orange-bg)}
.c-blue{color:var(--blue-text);background:var(--blue-bg)}.c-grey{color:var(--grey-text);background:var(--grey-bg)}
.c-green{color:var(--green-text);background:var(--green-bg)}
.drawer h3{margin:24px 0 6px;font-size:11px;line-height:16px;letter-spacing:0.06em;color:var(--text3)}
.drawer p.body{margin:0;font-size:14px;line-height:21px}
.drawer ol,.drawer ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:10px}
.drawer ul{gap:4px}
.drawer li{font-size:13px;line-height:18px}
.drawer .ev{font-family:"Geist Mono","JetBrains Mono",ui-monospace,monospace;font-size:12px;color:var(--text2)}
.drawer .perm-text{margin:0;font-size:13px;line-height:19px}
.drawer .fix{margin:0;padding:12px 14px;background:var(--box);border:1px solid var(--border);border-radius:8px;font-size:13px;line-height:19px}
.drawer .nofix{margin:24px 0 0;padding:12px 14px;background:var(--nofix-bg);border-radius:8px;font-size:13px;line-height:19px;color:var(--nofix)}
.fixes{margin-top:40px}
.fixes>p{margin:4px 0 16px;font-size:13px;line-height:19px;color:var(--text2)}
.fixes ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}
.fixes li{display:flex}
.card{flex:1;display:flex;flex-direction:column;justify-content:flex-start;align-items:stretch;min-width:0;padding:18px 20px;border-radius:12px;border:1px solid var(--border);background:var(--surface);text-align:left;box-shadow:var(--card-shadow);overflow-wrap:anywhere}
.card .n{display:block;font-size:22px;line-height:26px;font-weight:600;color:var(--num)}
.card .t{display:block;margin-top:6px;font-size:15px;line-height:21px;font-weight:600}
.card .b{display:block;margin-top:4px;font-size:13px;line-height:19px;color:var(--text2)}
.card .e{display:block;margin-top:8px;font-family:"Geist Mono",ui-monospace,monospace;font-size:11px;line-height:16px;color:var(--text3)}
.card .e span{display:block}
.notes{margin:20px 0 0;font-size:12px;line-height:18px;color:var(--text3)}
.notes+.notes{margin-top:6px}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

_JS = r"""
(function () {
  "use strict";
  var V = JSON.parse(document.getElementById("view-data").textContent);
  var root = document.documentElement;
  var original = "<!doctype html>\n" + root.outerHTML;
  var S = { sel: -1, info: -1, sys: false, write: false, out: false, theme: "light", map: false,
    open: {}, op: "", opTo: null };
  var OPS = ["R", "C", "U", "D", "send"];
  var VERBS = { R: ["reads", "read"], C: ["creates", "create"], U: ["edits", "edit"],
    D: ["deletes", "delete"], send: ["sends data to", "send data to"] };
  var n = V.ids.length;
  var preds = [], succs = [];
  for (var i = 0; i < n; i++) { preds.push([]); succs.push([]); }
  function link(a, b) { succs[a].push(b); preds[b].push(a); }
  // Walks follow known edges; a line that can't be resolved is possible reach (D-045).
  function unresolved(e) { return e.mode === "pos"; }
  V.edges.forEach(function (e) { if (!unresolved(e)) link(e.from, e.to); });
  V.agentLinks.forEach(function (p) { link(p[0], p[1]); });
  V.calls.forEach(function (p) { link(p[0], p[1]); });
  function walk(start, next) {
    var seen = {}, todo = [start];
    seen[start] = true;
    while (todo.length) {
      var k = todo.pop();
      next[k].forEach(function (m) { if (!seen[m]) { seen[m] = true; todo.push(m); } });
    }
    return seen;
  }
  function passes(e) {
    if (S.sys && !(e.mode === "sys" || e.mode === "unv")) return false;
    if (S.write && !e.ops.some(function (o) { return o === "C" || o === "U" || o === "D"; })) return false;
    if (S.out && e.ops.indexOf("send") < 0) return false;
    // An operation from the legend: only lines that do it.
    if (S.op && (e.ops.indexOf(S.op) < 0 || unresolved(e))) return false;
    // An operation icon: only that operation on that object, traced back to the agents.
    if (S.opTo && !(e.to === S.opTo.to && e.ops.indexOf(S.opTo.op) >= 0 && !unresolved(e))) return false;
    return true;
  }
  function filtering() { return S.sys || S.write || S.out || !!S.op || !!S.opTo; }
  function layoutKey() {
    var key = V.groups.filter(function (k) { return S.open[k]; })
      .map(function (k) { return V.ids[k]; }).sort().join(",");
    if (V.layouts.indexOf(key) >= 0) return key;
    return key ? V.layouts[V.layouts.length - 1] : "";
  }
  var header = document.querySelector("header.top");
  function placeDrawer() {
    if (drawer.hidden) return;
    var top = Math.max(16, header.getBoundingClientRect().bottom + 8);
    drawer.style.top = top + "px";
    drawer.style.maxHeight = Math.max(160, window.innerHeight - top - 16) + "px";
  }
  var OBJECT_OPS = ["R", "C", "U", "D"];
  // The lines that can't be resolved but may take part in the current trace.
  function possible(e, down) {
    if (!unresolved(e)) return false;
    var op = S.opTo ? S.opTo.op : S.op;
    if (op) return e.ops.indexOf(op) >= 0;
    if (S.sel < 0) return false;
    var kind = V.kinds[S.sel];
    if (kind === "endpoint") return e.ops.indexOf("send") >= 0;
    if (kind === "data") return e.ops.some(function (o) { return OBJECT_OPS.indexOf(o) >= 0; });
    return !!down[e.from];
  }
  function active() {
    var up = null, down = null, fUp = null, fData = null, pE = null, pN = null;
    if (S.sel >= 0) { up = walk(S.sel, preds); down = walk(S.sel, succs); }
    if (S.op || S.opTo || S.sel >= 0) {
      pE = {}; pN = {};
      V.edges.forEach(function (e, k) {
        if (!possible(e, down)) return;
        pE[k] = true; pN[e.to] = true;
        Object.keys(walk(e.from, preds)).forEach(function (a) { pN[a] = true; });
      });
    }
    if (filtering()) {
      fUp = {}; fData = {};
      V.edges.forEach(function (e, k) {
        if (!passes(e)) return;
        fData["e" + k] = true; fData[e.to] = true;
        var anc = walk(e.from, preds);
        Object.keys(anc).forEach(function (a) { fUp[a] = true; });
      });
    }
    // Each returns "on" (known), "maybe" (possible reach only) or "dim".
    function state(ok, maybe) { return ok ? "on" : maybe ? "maybe" : "dim"; }
    function pair(a, b) {
      var ok = true;
      if (up) ok = (up[a] && up[b]) || (down[a] && down[b]);
      if (ok && fUp) ok = fUp[a] && fUp[b];
      return state(!!ok, pN && pN[a] && pN[b]);
    }
    function node(a) {
      var ok = true;
      if (up) ok = up[a] || down[a];
      if (ok && fUp) ok = fUp[a] || fData[a];
      return state(!!ok, pN && pN[a]);
    }
    function edge(k) {
      var e = V.edges[k], ok = true;
      if (unresolved(e) && (up || fUp)) ok = false;
      if (ok && up) ok = (up[e.from] && up[e.to]) || (down[e.from] && down[e.to]);
      if (ok && fUp) ok = !!fData["e" + k];
      return state(!!ok, pE && pE[k]);
    }
    return { pair: pair, node: node, edge: edge, any: !!(up || fUp), pE: pE || {} };
  }
  function $(sel) { return document.querySelector(sel); }
  function all(sel) { return Array.prototype.slice.call(document.querySelectorAll(sel)); }
  function dim(el, on) {
    var value = on === true ? "on" : on === false ? "dim" : on;
    el.classList.toggle("dim", value === "dim");
    el.classList.toggle("maybe", value === "maybe");
  }
  var drawer = $("#drawer");
  var shownInfo = -1;
  function render() {
    root.setAttribute("data-theme", S.theme);
    root.classList.toggle("map-only", S.map);
    var key = layoutKey();
    all(".canvas").forEach(function (cv) { cv.hidden = cv.getAttribute("data-layout") !== key; });
    all("[data-toggle]").forEach(function (el) {
      el.setAttribute("aria-expanded", String(!!S.open[+el.getAttribute("data-toggle")]));
    });
    var A = active();
    all("[data-n]").forEach(function (el) {
      var k = +el.getAttribute("data-n");
      dim(el, A.node(k));
      el.classList.toggle("sel", S.sel === k);
    });
    all("[data-hit]").forEach(function (el) {
      el.setAttribute("aria-pressed", String(S.sel === +el.getAttribute("data-hit")));
    });
    all("[data-info]").forEach(function (el) {
      el.setAttribute("aria-expanded", String(S.info === +el.getAttribute("data-info")));
    });
    all("[data-p]").forEach(function (el) { dim(el, A.node(+el.getAttribute("data-p"))); });
    all("[data-e]").forEach(function (el) { dim(el, A.edge(+el.getAttribute("data-e"))); });
    all("[data-icop]").forEach(function (el) {
      var op = el.getAttribute("data-icop"), to = +el.getAttribute("data-icto");
      var mine = !!S.opTo && S.opTo.op === op && S.opTo.to === to;
      if (el.hasAttribute("role")) el.setAttribute("aria-pressed", String(mine));
      if ((S.op && op !== S.op) || (S.opTo && !mine)) el.classList.add("dim");
    });
    all("[data-lop]").forEach(function (el) {
      el.setAttribute("aria-pressed", String(S.op === el.getAttribute("data-lop")));
    });
    all("[data-pair]").forEach(function (el) {
      var p = el.getAttribute("data-pair").split(" ");
      dim(el, A.pair(+p[0], +p[1]));
    });
    all("[data-agent]").forEach(function (el) {
      var a = +el.getAttribute("data-agent");
      var states = V.agentLinks.filter(function (p) { return p[0] === a; })
        .map(function (p) { return A.pair(p[0], p[1]); });
      dim(el, !states.length || states.indexOf("on") >= 0 ? "on" : states.indexOf("maybe") >= 0 ? "maybe" : "dim");
    });
    all("[data-pick]").forEach(function (el) {
      var k = +el.getAttribute("data-pick");
      el.setAttribute("aria-pressed", String(k === S.sel || (k < 0 && S.sel < 0)));
    });
    ["sys", "write", "out"].forEach(function (f) {
      $("#f-" + f).setAttribute("aria-pressed", String(S[f]));
    });
    var tracing = S.sel >= 0 && !filtering();
    $("#st-hint").hidden = A.any;
    $("#st-filter").hidden = !(S.sys || S.write || S.out);
    $("#st-op").hidden = !S.op;
    $("#st-opto").hidden = !S.opTo;
    var shownCanvas = V.layouts.indexOf(key);
    var maybe = {}, paths = 0;
    Object.keys(A.pE).forEach(function (k) {
      var e = V.edges[+k];
      if (e.c === shownCanvas) maybe[e.from] = V.sizes[e.from] || 1;
    });
    var others = Object.keys(maybe).reduce(function (n, k) { return n + maybe[k]; }, 0);
    var also = others ? " · " + others + " target" + (others === 1 ? "" : "s") + " not analyzed may also" : "";
    all(".st-maybe").forEach(function (el) { el.textContent = also; });
    if (S.op) $("#st-op-name").textContent = V.opNames[S.op];
    if (S.opTo) {
      V.edges.forEach(function (e, k) { if (e.c === shownCanvas && A.edge(k) === "on") paths++; });
      var verb = VERBS[S.opTo.op][paths === 1 ? 0 : 1];
      $("#st-opto-text").textContent = paths + " path" + (paths === 1 ? " " : "s ") + verb + " " +
        V.titles[S.opTo.to] + also;
    }
    $("#st-trace").hidden = !tracing;
    $("#st-shown").textContent = V.filters.filter(function (f) { return S[f.key]; })
      .map(function (f) { return f.shown; }).join(" · ");
    if (S.sel >= 0) { $("#st-title").textContent = V.titles[S.sel]; }
    var tpl = S.info >= 0 ? document.getElementById("d-" + S.info) : null;
    if (tpl) {
      drawer.replaceChildren(tpl.content.cloneNode(true));
      drawer.hidden = false;
      drawer.querySelector(".close").addEventListener("click", function () { set({ info: -1 }); });
      placeDrawer();
      // A drawer that opens shows the top of its content, wherever the page is scrolled.
      if (shownInfo !== S.info) drawer.scrollTop = 0;
      shownInfo = S.info;
    } else {
      shownInfo = -1;
      drawer.hidden = true;
      drawer.replaceChildren();
    }
    if (S.map) {
      var scroller = $(".scroll"), top = Infinity;
      if (A.any) {
        all(".canvas:not([hidden]) [data-n]").forEach(function (el) {
          if (!el.classList.contains("dim")) top = Math.min(top, el.offsetTop);
        });
      }
      scroller.scrollTop = top === Infinity ? 0 : Math.max(0, top - 48);
    }
    var dark = S.theme === "dark";
    $("#theme-label").textContent = dark ? "Light theme" : "Dark theme";
    $("#theme").setAttribute("aria-label", dark ? "Switch to the light theme" : "Switch to the dark theme");
    var parts = [];
    if (S.map) parts.push("view=map");
    if (S.theme !== "light") parts.push("theme=" + S.theme);
    if (S.sel >= 0) parts.push("sel=" + encodeURIComponent(V.ids[S.sel]));
    if (S.info >= 0) parts.push("info=" + encodeURIComponent(V.ids[S.info]));
    var shown = ["sys", "write", "out"].filter(function (f) { return S[f]; });
    if (shown.length) parts.push("show=" + shown.join(","));
    var open = V.groups.filter(function (k) { return S.open[k]; });
    if (open.length) parts.push("open=" + open.map(function (k) { return encodeURIComponent(V.ids[k]); }).join(","));
    if (S.op) parts.push("op=" + S.op);
    if (S.opTo) parts.push("trace=" + S.opTo.op + ":" + encodeURIComponent(V.ids[S.opTo.to]));
    var hash = parts.length ? "#" + parts.join("&") : "";
    if (location.hash !== hash) history.replaceState(null, "", location.pathname + location.search + hash);
  }
  function set(change) { Object.keys(change).forEach(function (k) { S[k] = change[k]; }); render(); }
  function readHash() {
    S.sel = -1; S.info = -1; S.sys = false; S.write = false; S.out = false;
    S.theme = "light"; S.map = false; S.open = {}; S.op = ""; S.opTo = null;
    location.hash.replace(/^#/, "").split("&").forEach(function (part) {
      var kv = part.split("=");
      var value = decodeURIComponent(kv[1] || "");
      if (kv[0] === "theme" && (value === "dark" || value === "light")) S.theme = value;
      if (kv[0] === "view" && value === "map") S.map = true;
      if (kv[0] === "sel") S.sel = V.ids.indexOf(value);
      if (kv[0] === "info") S.info = V.ids.indexOf(value);
      if (kv[0] === "show") value.split(",").forEach(function (f) {
        if (f === "sys" || f === "write" || f === "out") S[f] = true;
      });
      if (kv[0] === "open") (kv[1] || "").split(",").forEach(function (id) {
        var k = V.ids.indexOf(decodeURIComponent(id));
        if (V.groups.indexOf(k) >= 0) S.open[k] = true;
      });
      if (kv[0] === "op" && OPS.indexOf(value) >= 0) S.op = value;
      if (kv[0] === "trace") {
        var at = value.indexOf(":"), op = value.slice(0, at), to = V.ids.indexOf(value.slice(at + 1));
        if (at > 0 && OPS.indexOf(op) >= 0 && to >= 0) S.opTo = { op: op, to: to };
      }
    });
  }
  function toMap() { $("#map-title").scrollIntoView({ block: "start" }); }
  // A box traces its lineage and opens its details; selecting it again clears both.
  all("[data-hit]").forEach(function (el) {
    el.addEventListener("click", function () {
      var k = +el.getAttribute("data-hit");
      set(S.sel === k && S.info === k ? { sel: -1, info: -1 } : { sel: k, info: k });
    });
  });
  // A group box expands to its targets, and collapses again (D-045).
  all("[data-toggle]").forEach(function (el) {
    el.addEventListener("click", function () {
      var k = +el.getAttribute("data-toggle"), open = {};
      Object.keys(S.open).forEach(function (g) { open[g] = S.open[g]; });
      open[k] = !open[k];
      set({ open: open });
    });
  });
  // An operation icon traces that operation on that object, back to the agents.
  function traceOp(el) {
    var op = el.getAttribute("data-icop"), to = +el.getAttribute("data-icto");
    var same = !!S.opTo && S.opTo.op === op && S.opTo.to === to;
    set({ opTo: same ? null : { op: op, to: to }, op: "" });
  }
  all("[data-icop]").forEach(function (el) {
    el.addEventListener("click", function () { traceOp(el); });
    if (el.hasAttribute("role")) el.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); traceOp(el); }
    });
  });
  all("[data-lop]").forEach(function (el) {
    el.addEventListener("click", function () {
      var op = el.getAttribute("data-lop");
      set({ op: S.op === op ? "" : op, opTo: null });
    });
  });
  all("[data-info]").forEach(function (el) {
    el.addEventListener("click", function () {
      var k = +el.getAttribute("data-info");
      set(S.info === k ? { info: -1 } : { sel: k, info: k });
    });
  });
  all("[data-pick]").forEach(function (el) {
    el.addEventListener("click", function () { set({ sel: +el.getAttribute("data-pick"), info: -1 }); });
  });
  all("[data-go]").forEach(function (el) {
    el.addEventListener("click", function () {
      var k = +el.getAttribute("data-go");
      set({ sel: k, info: k, sys: false, write: false, out: false, op: "", opTo: null });
      toMap();
    });
  });
  ["sys", "write", "out"].forEach(function (f) {
    $("#f-" + f).addEventListener("click", function () { var c = {}; c[f] = !S[f]; set(c); });
  });
  all(".clear-all").forEach(function (el) {
    el.addEventListener("click", function () {
      set({ sel: -1, info: -1, sys: false, write: false, out: false, op: "", opTo: null });
    });
  });
  $("#theme").addEventListener("click", function () { set({ theme: S.theme === "dark" ? "light" : "dark" }); });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    if (S.info >= 0) set({ info: -1 });
    else if (S.opTo || S.op) set({ opTo: null, op: "" });
    else if (S.sel >= 0) set({ sel: -1 });
  });
  function save(text, type, name) {
    var url = URL.createObjectURL(new Blob([text], { type: type }));
    var a = document.createElement("a");
    a.setAttribute("href", url);
    a.setAttribute("download", name);
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }
  $("#export-json").addEventListener("click", function () {
    save($("#report-data").textContent, "application/json", "blast-radius-report.json");
  });
  $("#download").addEventListener("click", function () {
    save(original, "text/html", "blast-radius-report.html");
  });
  // Back, forward, or an edited link: the hash is the state.
  window.addEventListener("hashchange", function () { readHash(); render(); });
  window.addEventListener("scroll", placeDrawer, { passive: true });
  window.addEventListener("resize", placeDrawer);
  readHash();
  render();
  if (!S.map && (S.sel >= 0 || filtering())) {
    requestAnimationFrame(function () { setTimeout(toMap, 0); });
  }
})();
"""

LOGO = (
    '<svg class="logo" aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none">'
    '<circle class="core" cx="12" cy="12" r="3.2" stroke="none"/>'
    '<circle cx="12" cy="12" r="7" stroke-opacity="0.45" stroke-width="1.6"/>'
    '<circle cx="12" cy="12" r="10.6" stroke-opacity="0.18" stroke-width="1.6"/></svg>'
)
THEME_ICON = (
    '<svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6"/>'
    '<path d="M8 2a6 6 0 0 1 0 12z" fill="currentColor" stroke="none"/></svg>'
)
CLOSE_ICON = '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16"><path d="M4 4l8 8M12 4l-8 8"/></svg>'


INFO_ICON = (
    '<svg aria-hidden="true" width="16" height="16" viewBox="0 0 16 16">'
    '<circle cx="8" cy="8" r="6.25"/><path d="M8 7.3v3.7M8 5v.01"/></svg>'
)


def _info(k: int, title: str) -> str:
    """The button that opens a box's details panel."""
    return (
        f'<button type="button" class="info" data-info="{k}" aria-expanded="false" '
        f'aria-controls="drawer" aria-label="{_e("Details: " + title)}">'
        f'<span class="ic">{INFO_ICON}</span></button>'
    )


def _box(
    k: int,
    kind: str,
    aria: str,
    title: str,
    inner: str,
    css_id: str | None = None,
    toggle: bool | None = None,
    expanded: bool | None = None,
) -> str:
    """A map box: selecting it highlights its lineage, or, for a group, expands or collapses
    it (D-045); its info button opens the details."""
    action = (
        f'data-toggle="{k}" aria-expanded="{str(bool(expanded)).lower()}"'
        if toggle
        else f'data-hit="{k}" aria-pressed="false"'
    )
    return (
        f'<div class="box {kind}" id="{css_id or f"n-{k}"}" data-n="{k}">'
        f'<button type="button" class="hit" {action} '
        f'aria-label="{_e(aria)}"><span class="in">{inner}</span></button>{_info(k, title)}</div>'
    )


def _evidence_lines(evidence: str) -> str:
    """Each ``file:line`` on its own line: a fix's evidence never runs off its card."""
    return "".join(f"<span>{_e(part)}</span>" for part in evidence.split(" · ") if part)


def _date(as_of: str) -> str:
    day = datetime.date.fromisoformat(as_of)
    return f"{day.day} {day.strftime('%b')} {day.year}"


HOP = 4


def _points(points: list[list[float]], hops: list[float] | None = None) -> str:
    """An SVG path through the points; a horizontal line hops over each x in ``hops``."""
    if not hops:
        return "M " + " L ".join(f"{p[0]:g} {p[1]:g}" for p in points)
    (x1, y), (x2, _) = points
    step = 1 if x2 > x1 else -1
    parts = [f"M {x1:g} {y:g}"]
    for x in sorted(hops, reverse=step < 0):
        # Sweep 1 bulges upward when the line runs left to right, 0 when right to left.
        parts.append(f"L {x - step * HOP:g} {y:g}")
        parts.append(f"A {HOP} {HOP} 0 0 {1 if step > 0 else 0} {x + step * HOP:g} {y:g}")
    parts.append(f"L {x2:g} {y:g}")
    return " ".join(parts)


class _Page:
    def __init__(self, report: Json) -> None:
        self.report = report
        self.map: Json = report["map"]
        # The collapsed layout first, then one per set of expanded groups (D-045).
        self.layouts: list[tuple[str, Json]] = [("", self.map)] + [
            (",".join(v["open"]), v) for v in self.map.get("variants", [])
        ]
        self.ids: list[str] = list(
            dict.fromkeys(
                b["id"]
                for _, found in self.layouts
                for b in [*found["agents"], *found["logic"], *found["dataBoxes"]]
            )
        )
        self.index = {node: i for i, node in enumerate(self.ids)}
        self.rules: list[str] = []
        self.edges: list[Json] = []
        self.agent_links: list[list[int]] = []
        self.calls: list[list[int]] = []

    def kinds(self) -> list[str]:
        """Each node's column: ``agent``, ``logic``, ``data``, or ``endpoint`` (data that
        leaves the org); a trace from it decides which unresolved lines may take part."""
        found: dict[str, str] = {}
        for _, layout in self.layouts:
            found |= {a["id"]: "agent" for a in layout["agents"]}
            found |= {b["id"]: "logic" for b in layout["logic"]}
            found |= {
                b["id"]: "endpoint" if b["leaves"] or b["maybe"] else "data"
                for b in layout["dataBoxes"]
            }
        return [found[n] for n in self.ids]

    def place(self, css_id: str, x: float, y: float, w: float, h: float) -> None:
        self.rules.append(f"#{css_id}{{left:{_px(x)};top:{_px(y)};width:{_px(w)};height:{_px(h)}}}")

    # ----- header and summary -----------------------------------------------------

    def header(self) -> str:
        snapshot = self.report["snapshot"]
        where = "Extracted snapshot" if snapshot["source"] == "org" else "Snapshot"
        return (
            '<header class="top"><div class="bar"><div class="brand">'
            f'{LOGO}<span class="name">blast radius</span><span class="for">for Agentforce</span></div>'
            f'<span class="scanned"><span class="dot" aria-hidden="true"></span>{_e(where)} · '
            f"scanned {_e(_date(self.report['run']['asOf']))}</span>"
            '<div class="actions">'
            '<button type="button" class="btn" id="theme" aria-label="Switch to the dark theme">'
            f'{THEME_ICON}<span id="theme-label">Dark theme</span></button>'
            '<button type="button" class="btn" id="export-json">Export JSON</button>'
            '<button type="button" class="btn primary" id="download">Download report</button></div>'
            "</div></header>"
        )

    def summary(self) -> str:
        figures = "".join(
            f'<li><div class="v{" alert" if f["alert"] else ""}">{_e(f["value"])}</div>'
            f'<div class="l">{_e(f["label"])}</div></li>'
            for f in self.map["figures"]
        )
        modes = self.map["modes"]
        total = self.map["connections"]
        aria = f"{total} data connections: " + ", ".join(
            f"{m['count']} {m['label'].lower()}" for m in modes
        )
        bar = "".join(
            f'<span class="sw-{m["mode"]} grow-{m["mode"]}"></span>' for m in modes if m["count"]
        )
        for m in modes:
            self.rules.append(f".grow-{m['mode']}{{flex:{m['count']}}}")
        key = "".join(
            f'<span class="k"><span class="sq sw-{m["mode"]}" aria-hidden="true"></span>'
            f"{_e(m['label'])} <b>{m['count']}</b></span>"
            for m in modes
        )
        return (
            '<p class="eyebrow">WHAT YOUR AGENTS CAN DO</p>'
            f"<h1>{_e(self.map['headline'])}</h1>"
            + (
                f'<p class="lede">{_e(self.map["headlineNote"])}</p>'
                if self.map["headlineNote"]
                else ""
            )
            + f'<ul class="figures" aria-label="Key figures">{figures}</ul>'
            f'<div class="modebar"><p class="cap">Data connections ({total})</p>'
            f'<div class="bar" role="img" aria-label="{_e(aria)}">{bar}</div>'
            f'<div class="key">{key}</div></div>'
        )

    # ----- the map ----------------------------------------------------------------

    def legend(self) -> str:
        lines = "".join(
            f'<span class="k"><svg aria-hidden="true" width="22" height="8" viewBox="0 0 22 8">'
            f'<path class="lk m-{m}" d="M1 4h20"/></svg>{_e(word)}</span>'
            for m, word in (
                ("sys", "Bypasses permissions"),
                ("unv", "Unverified"),
                ("usr", "Permission applies"),
                ("pos", "Can’t be resolved"),
            )
        )
        # Each operation filters the map to the lines that do it (D-045).
        icons = "".join(
            f'<button type="button" class="k opk" data-lop="{op}" aria-pressed="false" '
            f'aria-label="{_e("Show only " + OP_NAMES[op] + " lines")}">'
            f'<svg class="op glyph" aria-hidden="true" width="16" height="16" '
            f'viewBox="0 0 16 16">{ICONS[op]}</svg>{_e(OP_NAMES[op])}</button>'
            for op in ("R", "C", "U", "D", "send")
        )
        return (
            '<div class="legend" aria-label="Legend">'
            f'<div class="row">{lines}</div><div class="row">{icons}</div></div>'
        )

    def toolbar(self) -> str:
        agents = [
            '<button type="button" class="agent-btn all" data-pick="-1" aria-pressed="true">'
            '<span><span class="t">All agents</span><span class="s">every path</span></span></button>'
        ]
        for agent in self.map["agents"]:
            badge = agent["button"]
            agents.append(
                f'<button type="button" class="agent-btn" data-pick="{self.index[agent["id"]]}" aria-pressed="false">'
                f'<span class="av {badge["tone"]}" aria-hidden="true">{_e(badge["badge"])}</span>'
                f'<span><span class="t">{_e(agent["title"])}</span><span class="s">{_e(badge["sub"])}</span></span></button>'
            )
        filters = "".join(
            f'<button type="button" class="chipbtn" id="f-{f["key"]}" aria-pressed="false">{_e(f["label"])}</button>'
            for f in self.map["filters"]
        )
        return (
            '<div class="toolbar"><div class="agents" role="group" aria-label="Trace an agent">'
            f'{"".join(agents)}</div><span class="sep" aria-hidden="true"></span>'
            f'<span class="show-label">Show only</span>{filters}</div>'
            '<div class="status"><span class="live" aria-live="polite">'
            '<span id="st-hint">Showing every path in the org. Colour, and the mode under each name, '
            "show whether the agent user’s permission applies.</span>"
            '<span id="st-filter" hidden><span>Showing only <b id="st-shown"></b>.</span> '
            '<button type="button" class="linkbtn clear-all">Show everything</button></span>'
            '<span id="st-trace" hidden><span>Tracing <b id="st-title"></b>: everything it depends on '
            'and everything it reaches<span class="st-maybe"></span>.</span> '
            '<button type="button" class="linkbtn clear-all">Clear</button></span>'
            '<span id="st-op" hidden><span>Showing only <b id="st-op-name"></b> lines'
            '<span class="st-maybe"></span>.</span> '
            '<button type="button" class="linkbtn clear-all">Clear</button></span>'
            '<span id="st-opto" hidden><span id="st-opto-text"></span> '
            '<button type="button" class="linkbtn clear-all">Clear</button></span></span></div>'
        )

    def canvas(self) -> str:
        """Every layout's canvas; only the one for the open groups is shown (D-045)."""
        canvases = "".join(
            self._canvas(c, key, found) for c, (key, found) in enumerate(self.layouts)
        )
        return (
            f'<div class="mapwrap"><div class="scroll">{canvases}</div>'
            '<aside class="drawer" id="drawer" aria-label="Details" hidden></aside></div>'
        )

    def _canvas(self, c: int, key: str, m: Json) -> str:
        def pid(base: str, k: int) -> str:
            return f"{base}-{k}" if c == 0 else f"{base}{c}-{k}"

        self.rules.append(f"#cv-{c}{{width:{_px(m['width'])};height:{_px(m['height'])}}}")
        parts = []
        for i, column in enumerate(m["columns"]):
            self.rules.append(f"#{pid('col', i)}{{left:{_px(column['x'])}}}")
            parts.append(
                f'<div class="colhead" id="{pid("col", i)}" aria-hidden="true">{_e(column["label"])}</div>'
            )
        parts.append(self.lines(m, c))
        for agent in m["agents"]:
            k = self.index[agent["id"]]
            self.place(pid("n", k), agent["x"], agent["y"], agent["w"], agent["h"])
            inner = f'<span class="ttl">{_e(agent["title"])}</span><span class="ln3">{_e(agent["sub"])}</span>'
            parts.append(_box(k, "agent", agent["aria"], agent["title"], inner, pid("n", k)))
        for box in m["logic"]:
            k = self.index[box["id"]]
            self.place(pid("n", k), box["x"], box["y"], box["w"], box["h"])
            inner = (
                f'<span class="ln1">{_e(box["top"])}</span><span class="ttl">{_e(box["title"])}</span>'
                f'<span class="ln3"><span class="dot-{box["mode"]}" aria-hidden="true">● </span>'
                f"{_e(box['modeText'])}</span>"
            )
            kind = "logic group" if box.get("toggle") else "logic"
            parts.append(
                _box(
                    k,
                    kind,
                    box["aria"],
                    box["title"],
                    inner,
                    pid("n", k),
                    box.get("toggle"),
                    box.get("expanded"),
                )
            )
        for box in m["dataBoxes"]:
            k = self.index[box["id"]]
            self.place(pid("n", k), box["x"], box["y"], box["w"], box["h"])
            leaves = '<span class="leaves">LEAVES THE ORG</span>' if box["leaves"] else ""
            if box["maybe"]:
                leaves = '<span class="leaves may">MAY LEAVE THE ORG</span>'
            if box.get("tag"):
                leaves = f'<span class="leaves na">{_e(box["tag"])}</span>'
            # The shared Not analyzed box shows its operations once; its lines show none.
            ops = "".join(
                f'<svg class="op glyph" width="16" height="16" viewBox="0 0 16 16">{ICONS[op]}</svg>'
                for op in box.get("ops", [])
            )
            inner = (
                f'<span class="ttl">{_e(box["title"])}</span><span class="ln3">{_e(box["sub"])}</span>'
                f"{leaves}" + (f'<span class="bops" aria-hidden="true">{ops}</span>' if ops else "")
            )
            kind = "data maybe" if box["maybe"] else "data"
            parts.append(_box(k, kind, box["aria"], box["title"], inner, pid("n", k)))
        for perm in m["permissions"]:
            k = self.index[perm["for"]]
            self.place(pid("p", k), perm["x"], perm["y"], perm["w"], perm["h"])
            groups = "".join(
                f'<span class="hd">{_e(g["header"])}</span>'
                + "".join(
                    f'<span class="row"><b>{_e(r["label"])}</b><span class="t-{r["tone"]}">{_e(r["text"])}</span></span>'
                    for r in g["rows"]
                )
                + (f'<span class="note">{_e(g["note"])}</span>' if g.get("note") else "")
                for g in perm["groups"]
            )
            label = _e(PERMISSION_LABEL + self.map["details"][perm["for"]]["title"])
            title = self.map["details"][perm["for"]]["title"]
            parts.append(
                f'<div class="perm" id="{pid("p", k)}" data-p="{k}" role="group" '
                f'aria-label="{label}"><span class="in">{groups}</span>{_info(k, title)}</div>'
            )
        hidden = " hidden" if c else ""
        return (
            f'<div class="canvas" id="cv-{c}" data-layout="{_e(key)}" role="group"{hidden} '
            'aria-label="Map of every agent, the logic it runs, the data it touches and the agent user’s permission">'
            f"{''.join(parts)}</div>"
        )

    def lines(self, m: Json, c: int = 0) -> str:
        """One layout's lines. Operation icons are drawn last, above 44 px hit areas, so each
        is a button that traces its operation to its object (D-045)."""
        out = []
        hits = []
        icons = []
        for line in m["lines"]:
            d = _points(line["points"], line.get("hops"))
            if line["kind"] == "trunk":
                out.append(f'<path class="tr" data-agent="{self.index[line["from"]]}" d="{d}"/>')
            elif line["kind"] == "agent":
                pair = [self.index[line["from"]], self.index[line["to"]]]
                self.agent_links.append(pair)
                out.append(f'<path class="tr" data-pair="{pair[0]} {pair[1]}" d="{d}"/>')
            elif line["kind"] == "call":
                pair = [self.index[line["from"]], self.index[line["to"]]]
                self.calls.append(pair)
                out.append(f'<path class="call" data-pair="{pair[0]} {pair[1]}" d="{d}"/>')
            else:
                k = len(self.edges)
                to = self.index[line["to"]]
                self.edges.append(
                    {
                        "from": self.index[line["from"]],
                        "to": to,
                        "mode": line["mode"],
                        "ops": line["ops"],
                        "c": c,
                    }
                )
                target = self.map["details"][line["to"]]["title"]
                for i in line["icons"]:
                    where = f'data-e="{k}" data-icop="{i["op"]}" data-icto="{to}"'
                    hits.append(
                        f'<rect class="ichit" {where} x="{i["x"] - 13:g}" y="{i["y"] - 13:g}" '
                        'width="44" height="44" aria-hidden="true"/>'
                    )
                    label = _e(f"Trace {OP_NAMES[i['op']]} on {target}")
                    icons.append(
                        f'<g class="ic m-{line["mode"]}" {where} role="button" tabindex="0" '
                        f'aria-pressed="false" aria-label="{label}" '
                        f'transform="translate({i["x"]:g} {i["y"]:g})">'
                        f'<rect x="0.5" y="0.5" width="17" height="17" rx="8"/>'
                        f'<g class="glyph" transform="translate(1 1)">{ICONS[i["op"]]}</g>'
                        f"<title>{label}</title></g>"
                    )
                out.append(
                    f'<g class="ln m-{line["mode"]}" data-e="{k}" role="group" aria-label="{_e(line["aria"])}">'
                    f'<title>{_e(line["aria"])}</title><path d="{d}"/></g>'
                )
        for perm in m["permissions"]:
            y = perm["y"] + perm["h"] / 2
            k = self.index[perm["for"]]
            out.append(
                f'<path class="pc" data-p="{k}" d="M {perm["x"] - 16:g} {y:g} L {perm["x"]:g} {y:g}"/>'
            )
        return (
            f'<svg class="lines" width="{m["width"]:g}" height="{m["height"]:g}" '
            f'viewBox="0 0 {m["width"]:g} {m["height"]:g}">{"".join(out)}'
            f'<g class="ichits">{"".join(hits)}</g><g class="icons">{"".join(icons)}</g></svg>'
        )

    # ----- details, fixes, footer ------------------------------------------------------

    def templates(self) -> str:
        out = []
        for node, k in self.index.items():
            d = self.map["details"][node]
            chips = "".join(
                f'<span class="chip c-{tone}">{_e(text)}</span>' for text, tone in d["chips"]
            )
            split = "".join(
                f"<h3>{heading}</h3><ul>" + "".join(f"<li>{_e(x)}</li>" for x in d[key]) + "</ul>"
                for key, heading in (("known", "WHAT’S KNOWN"), ("unknown", "NOT ANALYZED"))
                if d.get(key)
            )
            steps = ""
            if d["steps"]:
                steps = (
                    "<h3>EVIDENCE</h3><ol>"
                    + "".join(
                        f'<li>{_e(s["text"])}<br><span class="ev">{_e(s["ev"])}</span></li>'
                        for s in d["steps"]
                    )
                    + "</ol>"
                )
            perm = (
                f'<h3>AGENT USER’S PERMISSION</h3><p class="perm-text">{_e(d["perm"])}</p>'
                if d["perm"]
                else ""
            )
            fix = (
                f'<h3>FIX</h3><p class="fix">{_e(d["fix"])}</p>'
                if d["fix"]
                else '<p class="nofix">Nothing to fix here: the agent user’s permissions apply.</p>'
            )
            out.append(
                f'<template id="d-{k}"><div class="head"><span class="kind">{_e(d["kind"])}</span>'
                f'<button type="button" class="close" aria-label="Close details">{CLOSE_ICON}</button></div>'
                f'<h2>{_e(d["title"])}</h2><p class="sub">{_e(d["sub"])}</p>'
                f'<div class="chips">{chips}</div>{split}<h3>WHY</h3><p class="body">{_e(d["why"])}</p>'
                f"{steps}{perm}{fix}</template>"
            )
        return "".join(out)

    def fixes(self) -> str:
        cards = "".join(
            f'<li><button type="button" class="card" data-go="{self.index.get(f["select"], -1)}">'
            f'<span class="n" aria-hidden="true">{n:02d}</span><span class="t">{_e(f["title"])}</span>'
            f'<span class="b">{_e(f["body"])}</span><span class="e">{_evidence_lines(f["evidence"])}</span></button></li>'
            for n, f in enumerate(self.map["fixes"], start=1)
        )
        if not cards:
            body = "<p>No findings at the analyzed coverage. This doesn’t mean safe.</p>"
        else:
            body = (
                "<p>Ordered by what an agent could do with it. Select one to trace it on the map.</p>"
                f"<ol>{cards}</ol>"
            )
        words = {
            "found": "found {n}",
            "nothingFound": "checked, nothing found",
            "needsConfig": "needs config",
        }
        rules = " · ".join(
            f"{r['rule']} {r['name']}: {words[r['status']].format(n=r['findings'])}"
            for r in self.map["rules"]
        )
        coverage = self.report["coverage"]["overall"]
        notes = [" ".join(self.map["notes"]), f"Rules: {rules}."]
        cover = f"Coverage: {coverage['resolved']} of {coverage['total']} steps analyzed."
        if self.map["notWords"]:
            cover = cover[:-1] + f"; {self.map['notWords']}, treated as the worst case:"
        notes.append(cover)
        # One short line per site; the full reason is in the drawer of what owns it.
        notes += [f"{u['where']} {u['what']}" for u in self.map["unresolvedLines"]]
        notes.append(
            "Not affiliated with or endorsed by Salesforce, Inc. “Salesforce” and "
            "“Agentforce” are used only to describe what the tool works with."
        )
        footer = "".join('<p class="notes">' + _e(n) + "</p>" for n in notes)
        return (
            '<section class="fixes" aria-labelledby="fix-title"><h2 id="fix-title">Fix these first</h2>'
            f"{body}{footer}</section>"
        )


def render(report: Json) -> str:
    """The self-contained HTML report for one scan report."""
    page = _Page(report)
    header = page.header()
    summary = page.summary()
    map_head = (
        '<div class="map-head"><div class="intro"><h2 id="map-title">Every path, from agent to data</h2>'
        "<p>Agent, the logic it runs, the logic that calls, the data it touches, and whether the agent "
        "user’s permission applies. Select any box, or an agent below, to trace it.</p></div>"
        f"{page.legend()}</div>"
    )
    toolbar = page.toolbar()
    canvas = page.canvas()
    fixes = page.fixes()
    templates = page.templates()
    view = {
        "ids": page.ids,
        "titles": [page.map["details"][n]["title"] for n in page.ids],
        "edges": page.edges,
        "agentLinks": page.agent_links,
        "calls": page.calls,
        "filters": page.map["filters"],
        "groups": [page.index[g] for g in page.map.get("groups", [])],
        "layouts": [key for key, _ in page.layouts],
        "kinds": page.kinds(),
        # A group box stands for this many targets (D-045).
        "sizes": {page.index[g]: n for g, n in page.map.get("groupSizes", {}).items()},
        "opNames": OP_NAMES,
    }
    css = _CSS + "\n" + "\n".join(page.rules) + "\n"
    policy = (
        f"default-src 'none'; script-src '{_hash(_JS)}'; style-src '{_hash(css)}'; "
        "img-src 'none'; connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    return (
        "<!doctype html>\n"
        '<html lang="en" data-theme="light"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>Blast radius: org map</title><style>{css}</style></head>\n"
        f"<body>{header}<main>{summary}"
        f'<section class="map-card" aria-labelledby="map-title">{map_head}{toolbar}{canvas}</section>'
        f"{fixes}</main>\n{templates}\n"
        f'<script type="application/json" id="view-data">{embed_json(view)}</script>\n'
        f'<script type="application/json" id="report-data">{embed_json(report)}</script>\n'
        f"<script>{_JS}</script></body></html>\n"
    )

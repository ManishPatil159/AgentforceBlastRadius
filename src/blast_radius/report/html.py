"""The self-contained HTML page: all agents, then one agent's access, paths, findings, coverage.

Every string that comes from metadata is untrusted. Python escapes all text it
writes into the page, including the inspector's content, which it writes into
``<template>`` elements; the script only clones those, toggles classes and
attributes, sorts and filters existing rows, and never builds HTML from strings.
The embedded JSON can't close its own script tag, and the Content-Security-Policy
allows just this page's own script and style, by hash, and no connections.
"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from collections.abc import Callable
from itertools import pairwise

from blast_radius.common import Json
from blast_radius.report.layout import (
    LINE_H,
    PERMISSION_TEXT_X,
    ROW_H,
    TAG_TEXT,
    Box,
    diagram,
    tag_width,
)
from blast_radius.report.view import (
    ASSUMPTION_TEXT,
    COLUMNS,
    CONFIDENCE_TEXT,
    IDENTITY_TEXT,
    KIND_TEXT,
    MODE_TEXT,
    OP_LABELS,
    OTHER_OBJECTS,
    PERMISSION_ICON,
    PERMISSION_STATES,
    RULE_NAMES,
    RUN_IN_MODE_TEXT,
    STATES,
    VERBS,
    AgentGraph,
    AgentLine,
    Cell,
    Counts,
    Crumb,
    Row,
    agent_line,
    confirmed,
    crumbs,
    evidence_text,
    finding_order,
    headline,
    join_words,
    owner_operations,
    permission_rows,
    plural,
    shared_users,
    site_text,
    worst_cell,
)

# Control and bidirectional-override characters could disguise what a label says.
_HIDDEN = re.compile("[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2060-\u2069\ufeff]")
_TABS = (
    ("all", "All agents", "Which agents can change what?"),
    ("overview", "Overview", "What can this agent do?"),
    ("access", "Access", "Every access, with its reason."),
    ("paths", "Paths", "How does it reach the data?"),
    ("findings", "Findings", "What should I fix first?"),
    ("coverage", "Coverage", "How much was analyzed?"),
)
GLOSSARY = {
    "system mode": (
        "Code runs without the agent user's object and field permissions. Sharing may still "
        "limit which records it sees, depending on how the class or Flow is declared."
    ),
    "user mode": "Code runs with the agent user's permissions, so it can only do what that user may.",
    "sharing": "Record-level access. Code that runs without sharing can see records the user can't.",
    "View All": (
        "A permission that lets the user read every record of an object, whatever the sharing."
    ),
    "unresolved step": (
        "A step whose target the tool can't work out from the code, such as a query built at "
        "runtime. It is counted as able to reach any object, and the reason says why."
    ),
    "unverified assumption": (
        "Salesforce doesn't document how Agentforce runs a Flow that an agent starts directly. "
        "The tool assumes system mode, the riskier option, and marks what depends on it."
    ),
}
_LINK_DRAW_ORDER = ("structure", "possible", "user", "assumed", "system")
_SEVERITY_WORD = {"high": "High", "medium": "Medium", "low": "Low", "info": "Info"}
_STATE_RANK = ("system", "assumed", "permission", "possible", "unused")


def _e(value: object) -> str:
    return html.escape(_HIDDEN.sub("\ufffd", str(value)), quote=True)


def embed_json(value: object) -> str:
    """JSON that is safe inside a script element: no ``<``, ``>`` or ``&`` survives."""
    text = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return text.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def _hash(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode(
        "ascii"
    )


_CSS = """
:root,[data-theme=dark]{color-scheme:dark;
--bg:#1C2127;--nav:#252A31;--card:#2F343C;--raised:#383E47;--border:#404854;--text:#F6F7F9;--muted:#ABB3BF;
--primary:#4C90F0;--success:#32A467;--warning:#EC9A3C;--danger:#E76A6E;
--primary-text:#8ABBFF;--success-text:#72CA9B;--warning-text:#FBB360;--danger-text:#FA999C;
--primary-tint:rgba(76,144,240,.18);--success-tint:rgba(50,164,103,.18);--warning-tint:rgba(236,154,60,.18);
--danger-tint:rgba(231,106,110,.18);--neutral-tint:rgba(171,179,191,.14);--canvas:#1C2127;--focus:#8ABBFF;
--hover:#383E47;--edge:#5F6B7C;--shadow:0 8px 24px rgba(0,0,0,.45)}
[data-theme=light]{color-scheme:light;
--bg:#F6F7F9;--nav:#EDEFF2;--card:#FFFFFF;--raised:#E5E8EB;--border:#D3D8DE;--text:#1C2127;--muted:#5F6B7C;
--primary:#2D72D2;--success:#238551;--warning:#C87619;--danger:#CD4246;
--primary-text:#215DB0;--success-text:#1C6E42;--warning-text:#935610;--danger-text:#AC2F33;
--primary-tint:rgba(45,114,210,.1);--success-tint:rgba(35,133,81,.1);--warning-tint:rgba(200,118,25,.1);
--danger-tint:rgba(205,66,70,.1);--neutral-tint:rgba(95,107,124,.1);--canvas:#F6F7F9;--focus:#2D72D2;
--hover:#EDEFF2;--edge:#ABB3BF;--shadow:0 8px 24px rgba(17,20,24,.15)}
*{box-sizing:border-box}
html,body{margin:0}
body{background:var(--bg);color:var(--text);font-variant-numeric:tabular-nums;
font:14px/20px -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif}
code,.mono{font-family:ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",Menlo,monospace;font-size:12px;line-height:16px}
h1{font-size:20px;line-height:28px;margin:0;font-weight:600}
h2{font-size:16px;line-height:24px;margin:0;font-weight:600}
h3{font-size:14px;line-height:20px;margin:0 0 8px;font-weight:600}
p{margin:0 0 8px}
.small{font-size:12px;line-height:16px;color:var(--muted)}
.muted{color:var(--muted)}
.section-title{font-size:14px;line-height:20px;font-weight:600;color:var(--muted);margin:0 0 8px}
button,input{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
.ic{width:16px;height:16px;flex:none;fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}
.nav{position:sticky;top:0;z-index:20;background:var(--nav);border-bottom:1px solid var(--border)}
.bar{max-width:1680px;margin:0 auto;padding:0 24px;display:flex;align-items:center;gap:16px}
.bar.top{height:48px}
.brand{font-weight:600;white-space:nowrap}
.spacer{flex:1}
.btn{display:inline-flex;align-items:center;gap:8px;background:var(--raised);border:1px solid var(--border);border-radius:3px;
padding:4px 8px;cursor:pointer;font-size:14px;line-height:20px;text-align:left;transition:background-color .14s,border-color .14s}
.btn:hover{background:var(--hover);border-color:var(--muted)}
.btn.minimal{background:none;border-color:transparent;color:var(--primary-text)}
.btn.minimal:hover{background:var(--primary-tint)}
.tabs{gap:0;height:40px;align-items:stretch}
.tab{display:flex;align-items:center;gap:8px;background:none;border:0;border-bottom:2px solid transparent;color:var(--muted);
padding:0 16px;cursor:pointer;font-size:14px;transition:color .14s,border-color .14s}
.tab:hover{color:var(--text)}
.tab[aria-selected=true]{color:var(--text);border-bottom-color:var(--primary);font-weight:600}
.tab .kbd{font-size:12px;line-height:16px;color:var(--muted);border:1px solid var(--border);border-radius:3px;padding:0 4px;font-weight:400}
.picker{position:relative}
.picker>.btn{min-width:256px;justify-content:space-between}
.menu{position:absolute;top:40px;left:0;z-index:30;width:320px;background:var(--card);border:1px solid var(--border);
border-radius:3px;box-shadow:var(--shadow);padding:8px}
.search{display:flex;align-items:center;gap:8px;border:1px solid var(--border);border-radius:3px;padding:4px 8px;background:var(--bg)}
.search input{flex:1;border:0;background:none;outline:none;padding:0;min-width:0}
.menu ul{list-style:none;margin:8px 0 0;padding:0;max-height:320px;overflow:auto}
.menu li{display:flex;justify-content:space-between;gap:8px;padding:8px;border-radius:3px;cursor:pointer}
.menu li:hover,.menu li.active{background:var(--hover)}
.menu li[aria-selected=true]{font-weight:600}
.page{max-width:1680px;margin:0 auto;padding:24px;display:grid;grid-template-columns:minmax(0,1fr) 320px;gap:16px;align-items:start}
.tab-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px 16px;margin-bottom:16px}
.tab-head .sub{font-size:16px;line-height:24px;color:var(--muted);margin:0}
.inspector{position:sticky;top:104px;max-height:calc(100vh - 120px);overflow:auto;background:var(--card);
border:1px solid var(--border);border-radius:3px;transition:transform .16s}
.inspector>header{display:flex;align-items:center;justify-content:space-between;padding:8px 16px;
border-bottom:1px solid var(--border);background:var(--nav);position:sticky;top:0}
.inspector>header h2{font-size:14px;line-height:20px}
#inspector-body{padding:16px;overflow-wrap:anywhere}
#inspector-body section{margin-top:16px}
.card{background:var(--card);border:1px solid var(--border);border-radius:3px;margin-bottom:16px}
.card-head{padding:16px 16px 0}
.card-head .sub{font-size:12px;line-height:16px;color:var(--muted);margin:4px 0 0}
.card-body{padding:16px}
.card-foot{padding:8px 16px;border-top:1px solid var(--border);display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
.card.flush>.card-body{padding:16px 0 0}
.callout{border-left:3px solid var(--border)}
.callout.danger{border-left-color:var(--danger)}.callout.warning{border-left-color:var(--warning)}.callout.primary{border-left-color:var(--primary)}
.callout .lead{font-size:16px;line-height:24px;margin:0 0 8px}
.callout .lead:last-child{margin-bottom:0}
.facts{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;margin-bottom:16px}
.facts .card{margin:0}
.value{font-size:24px;line-height:32px;font-weight:600}
.value span{font-size:14px;font-weight:400;color:var(--muted)}
.tag{display:inline-flex;align-items:center;gap:4px;font-size:12px;line-height:16px;padding:2px 8px 2px 4px;border-radius:3px;
background:var(--neutral-tint);color:var(--text);white-space:nowrap;border:1px solid transparent;vertical-align:middle}
.tag.plain{padding-left:8px}
.tag.danger{background:var(--danger-tint);color:var(--danger-text)}
.tag.warning{background:var(--warning-tint);color:var(--warning-text)}
.tag.primary{background:var(--primary-tint);color:var(--primary-text)}
.tag.success{background:var(--success-tint);color:var(--success-text)}
.tag.possible{background:none;border:1px dashed var(--muted);color:var(--muted)}
.tag.neutral{color:var(--muted)}
.row{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.kv{display:grid;grid-template-columns:auto 1fr;gap:8px 16px;margin:0}
.kv dt{color:var(--muted)}.kv dd{margin:0}
.matrix{border-collapse:separate;border-spacing:4px;width:100%;table-layout:fixed}
.matrix th{font-size:12px;line-height:16px;color:var(--muted);font-weight:600;text-align:left;padding:0 8px 4px}
.matrix th.obj{width:22%}
.matrix td.obj{font-weight:600;padding:0 8px;overflow-wrap:anywhere}
.cell{display:flex;align-items:center;gap:8px;width:100%;height:32px;padding:0 8px;border-radius:3px;overflow:hidden;
border:1px solid transparent;background:var(--neutral-tint);cursor:pointer;text-align:left;font-size:12px;line-height:16px;
white-space:nowrap;transition:border-color .14s,box-shadow .14s}
.cell:hover{border-color:var(--muted)}
.cell.s-system{background:var(--danger-tint);color:var(--danger-text)}
.cell.s-assumed{background:var(--warning-tint);color:var(--warning-text)}
.cell.s-permission{background:var(--primary-tint);color:var(--primary-text)}
.cell.s-possible{background:none;border:1px dashed var(--muted);color:var(--muted)}
.cell.s-unused{color:var(--muted)}
.cell.empty{background:none;color:var(--muted);cursor:default;justify-content:center}
.cell .small{color:inherit;opacity:.85}
.selected.cell,.selected>.cell{box-shadow:0 0 0 2px var(--focus)}
.related.cell{box-shadow:0 0 0 1px var(--focus)}
.legend{display:flex;flex-wrap:wrap;gap:8px 24px;font-size:12px;line-height:16px;color:var(--muted)}
.legend span{display:inline-flex;align-items:center;gap:8px}
.legend strong{color:var(--text);font-weight:600}
.legend svg.line{width:32px;height:12px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:16px}
.chip{display:inline-flex;align-items:center;gap:8px;border:1px solid var(--border);border-radius:16px;background:none;
padding:4px 16px;cursor:pointer;font-size:12px;line-height:16px;transition:background-color .14s}
.chip:hover{background:var(--hover)}
.chip[aria-pressed=true]{background:var(--primary-tint);border-color:var(--primary);color:var(--primary-text)}
.scroll{max-height:560px;overflow:auto;border:1px solid var(--border);border-radius:3px}
table.dense{border-collapse:separate;border-spacing:0;width:100%}
.dense th{position:sticky;top:0;z-index:1;background:var(--nav);text-align:left;font-size:12px;font-weight:600;
color:var(--muted);height:32px;padding:0 8px;border-bottom:1px solid var(--border);white-space:nowrap}
.dense th .sort{background:none;border:0;padding:0;cursor:pointer;display:inline-flex;align-items:center;gap:4px;color:inherit;font-weight:600}
.dense th .sort .ic{width:12px;height:12px;opacity:.6}
.dense th[aria-sort] .sort{color:var(--text)}
.dense td{height:32px;padding:0 8px;border-bottom:1px solid var(--border);vertical-align:middle;
max-width:360px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dense td.wrap{white-space:normal;padding:8px}
.dense tbody tr:last-child td{border-bottom:0}
.dense tbody tr{transition:background-color .14s}
.dense tbody tr:hover{background:var(--hover)}
.dense tr[data-select]{cursor:pointer}
.dense tr.selected{background:var(--primary-tint)}
.dense tr.related{box-shadow:inset 3px 0 0 var(--focus)}
.num,.dense th.num{text-align:right}
.dense th.num .sort{flex-direction:row-reverse}
.dense tr.empty-row td{color:var(--muted);text-align:center}
.canvas{background:var(--canvas);border-top:1px solid var(--border);overflow:auto}
.paths{display:block}
.col-title{font-size:12px;fill:var(--muted);font-weight:600;letter-spacing:.04em}
.box{cursor:pointer}
.box .frame{fill:var(--card);stroke:var(--border);stroke-width:1;transition:stroke .14s,fill .14s}
.box.dashed .frame{stroke:var(--muted);stroke-dasharray:4 3}
.box .t{font-size:14px;font-weight:600;fill:var(--text)}
.box .s,.box .c{font-size:12px;fill:var(--muted)}
.box .tagbg{fill:none;stroke:var(--muted);stroke-width:1;stroke-dasharray:2 2}
.box .tagtx{font-size:12px;fill:var(--muted)}
.box:hover .frame{fill:var(--hover)}
.box.perm{cursor:default}
.box.perm:hover .frame{fill:var(--card)}
.box:focus{outline:none}
.box:focus-visible .frame,.box.selected .frame{stroke:var(--focus);stroke-width:2;stroke-dasharray:none}
.perm .op{font-size:12px;font-weight:600;fill:var(--text)}
.perm .st{font-size:12px}
.perm .st.danger{fill:var(--danger-text)}.perm .st.warning{fill:var(--warning-text)}.perm .st.primary{fill:var(--primary-text)}
.perm .st.neutral,.perm .st.possible{fill:var(--muted)}
.perm .sic{stroke-width:1.5;fill:none;stroke-linecap:round;stroke-linejoin:round}
.perm .sic.danger{stroke:var(--danger-text)}.perm .sic.warning{stroke:var(--warning-text)}.perm .sic.primary{stroke:var(--primary-text)}
.perm .sic.neutral,.perm .sic.possible{stroke:var(--muted)}
.perm .rule{stroke:var(--border);stroke-width:1}
.link{fill:none;stroke:var(--edge);stroke-width:1}
.link.user{stroke:var(--primary);stroke-width:2}
.link.assumed{stroke:var(--warning);stroke-width:3}
.link.system{stroke:var(--danger);stroke-width:3}
.link.possible{stroke:var(--muted);stroke-width:1.5;stroke-dasharray:5 4}
.tie{fill:none;stroke:var(--edge);stroke-width:1;stroke-dasharray:2 3}
.oplabel rect{fill:var(--canvas);stroke:currentColor;stroke-width:1}
.oplabel text{font-size:12px;font-weight:600;fill:currentColor}
.oplabel.user{color:var(--primary-text)}.oplabel.assumed{color:var(--warning-text)}.oplabel.system{color:var(--danger-text)}
.oplabel.possible,.oplabel.structure{color:var(--muted)}
svg .box,svg .link,svg .oplabel{transition:opacity .14s}
svg.dim .box,svg.dim .link,svg.dim .oplabel{opacity:.2}
svg.dim .hl{opacity:1}
.box.hl .frame{stroke:var(--focus);stroke-width:2}
.link.structure.hl{stroke:var(--muted);stroke-width:1.5}
.finding{cursor:pointer;transition:border-color .14s,box-shadow .14s}
.finding:hover{border-color:var(--muted)}
.finding.selected{border-color:var(--focus);box-shadow:0 0 0 1px var(--focus)}
.finding.related{border-color:var(--focus)}
.crumbs{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;margin:0 0 8px}
.crumbs .sep{color:var(--muted)}
.crumbs code{background:var(--neutral-tint);padding:2px 4px;border-radius:3px}
.crumbs .op{font-weight:600}
ol.steps{margin:0;padding-left:24px}
ol.steps li{margin:0 0 8px}
ol.steps code.small{display:block;color:var(--muted)}
details.card>summary{cursor:pointer;padding:16px;font-weight:600}
details.card>summary .small{font-weight:400;margin-left:8px}
details.card[open]>summary{border-bottom:1px solid var(--border)}
ul.plain{margin:0;padding-left:16px}
ul.plain li{margin:0 0 8px}
.meter{display:block;width:100%;height:8px;margin-top:8px}
.meter .track{fill:var(--neutral-tint)}.meter .fill{fill:var(--muted)}.meter.good .fill{fill:var(--success)}
.term{border-bottom:1px dotted var(--muted);cursor:help;position:relative}
.term:hover::after,.term:focus::after{content:attr(data-tip);position:absolute;left:0;top:calc(100% + 8px);z-index:40;width:280px;
background:var(--raised);color:var(--text);border:1px solid var(--border);border-radius:3px;padding:8px;box-shadow:var(--shadow);
font-size:12px;line-height:16px;font-weight:400;white-space:normal;text-transform:none;letter-spacing:0}
footer{max-width:1680px;margin:0 auto;padding:8px 24px 32px}
footer>h2{margin-bottom:16px}
.glossary{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:0 0 16px}
.glossary dt{font-weight:600}.glossary dd{margin:4px 0 0;color:var(--muted);font-size:12px;line-height:16px}
.empty-state{color:var(--muted);padding:24px 16px;text-align:center}
[hidden]{display:none!important}
@media (max-width:1099px){
.page{grid-template-columns:minmax(0,1fr)}
.inspector{position:fixed;top:0;right:0;bottom:0;z-index:50;width:min(400px,92vw);max-height:none;transform:translateX(105%);box-shadow:var(--shadow)}
body.inspecting .inspector{transform:none}
.facts{grid-template-columns:repeat(2,minmax(0,1fr))}
.glossary{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
@media print{
:root,[data-theme]{color-scheme:light;--bg:#FFFFFF;--nav:#EDEFF2;--card:#FFFFFF;--raised:#E5E8EB;--border:#D3D8DE;
--text:#1C2127;--muted:#5F6B7C;--primary:#2D72D2;--success:#238551;--warning:#C87619;--danger:#CD4246;
--primary-text:#215DB0;--success-text:#1C6E42;--warning-text:#935610;--danger-text:#AC2F33;--canvas:#FFFFFF;--edge:#ABB3BF}
.nav,.inspector,.chips,.card-foot .btn{display:none!important}
.page{display:block;padding:0}
[role=tabpanel][hidden],.agent-view[hidden]{display:block!important}
.card,.callout,.canvas{break-inside:avoid}
.scroll{max-height:none;overflow:visible}
.dense th{position:static}
.dense td{white-space:normal}}
"""

_JS = """
(function () {
  'use strict';
  var root = document.documentElement;
  var view = JSON.parse(document.getElementById('view-data').textContent);
  var body = document.getElementById('inspector-body');
  var empty = document.getElementById('t-empty');
  var tabs = ['all', 'overview', 'access', 'paths', 'findings', 'coverage'];
  var state = {tab: 'all', agent: '0', sel: '', theme: 'dark'};

  function all(selector, scope) { return Array.prototype.slice.call((scope || document).querySelectorAll(selector)); }
  function writeHash() {
    var parts = ['tab=' + state.tab, 'agent=' + encodeURIComponent(view.agents[Number(state.agent)] || '')];
    if (state.sel) { parts.push('sel=' + encodeURIComponent(state.sel)); }
    if (state.theme === 'light') { parts.push('theme=light'); }
    history.replaceState(null, '', '#' + parts.join('&'));
  }

  // Theme, kept in memory and in the hash.
  var themeButton = document.getElementById('theme');
  function setTheme(name) {
    state.theme = name;
    root.setAttribute('data-theme', name);
    themeButton.setAttribute('aria-pressed', String(name === 'light'));
    document.getElementById('theme-label').textContent = name === 'light' ? 'Dark theme' : 'Light theme';
    writeHash();
  }
  themeButton.addEventListener('click', function () { setTheme(state.theme === 'light' ? 'dark' : 'light'); });

  // Tabs.
  function showTab(name) {
    if (tabs.indexOf(name) < 0) { name = 'all'; }
    state.tab = name;
    all('[role=tab]').forEach(function (tab) {
      var on = tab.getAttribute('data-tab') === name;
      tab.setAttribute('aria-selected', String(on));
      tab.tabIndex = on ? 0 : -1;
      document.getElementById('panel-' + tab.getAttribute('data-tab')).hidden = !on;
    });
    writeHash();
  }

  // Agent picker: a searchable list that drives every tab but All agents.
  var picker = document.getElementById('agent-button');
  var menu = document.getElementById('agent-menu');
  var search = document.getElementById('agent-search');
  var options = all('#agent-list [data-agent]');
  function showAgent(index) {
    state.agent = String(index);
    all('[data-agent-view]').forEach(function (item) { item.hidden = item.getAttribute('data-agent-view') !== state.agent; });
    options.forEach(function (option) {
      option.setAttribute('aria-selected', String(option.getAttribute('data-agent') === state.agent));
    });
    var chosen = options[Number(state.agent)];
    if (chosen) { document.getElementById('agent-name').textContent = chosen.getAttribute('data-label'); }
    writeHash();
  }
  function visible() { return options.filter(function (o) { return !o.hidden; }); }
  function activate(option) {
    options.forEach(function (o) { o.classList.toggle('active', o === option); });
    if (option) { option.scrollIntoView({block: 'nearest'}); }
  }
  function filterMenu() {
    var query = search.value.trim().toLowerCase();
    options.forEach(function (o) { o.hidden = Boolean(query) && o.textContent.toLowerCase().indexOf(query) < 0; });
    document.getElementById('agent-none').hidden = visible().length > 0;
    activate(visible()[0] || null);
  }
  function openMenu() {
    menu.hidden = false;
    picker.setAttribute('aria-expanded', 'true');
    search.value = '';
    filterMenu();
    search.focus();
  }
  function closeMenu(focus) {
    menu.hidden = true;
    picker.setAttribute('aria-expanded', 'false');
    if (focus) { picker.focus(); }
  }
  function chooseAgent(index) {
    closeMenu(true);
    if (index !== state.agent) { clear(); showAgent(index); }
    if (state.tab === 'all') { showTab('overview'); }
  }
  picker.addEventListener('click', function () { if (menu.hidden) { openMenu(); } else { closeMenu(true); } });
  search.addEventListener('input', filterMenu);
  search.addEventListener('keydown', function (event) {
    var list = visible();
    var index = list.indexOf(options.filter(function (o) { return o.classList.contains('active'); })[0]);
    if (event.key === 'ArrowDown') { event.preventDefault(); activate(list[Math.min(list.length - 1, index + 1)] || null); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); activate(list[Math.max(0, index - 1)] || null); }
    else if (event.key === 'Enter' && index >= 0) { event.preventDefault(); chooseAgent(list[index].getAttribute('data-agent')); }
    else if (event.key === 'Escape') { event.preventDefault(); closeMenu(true); }
  });
  options.forEach(function (option) {
    option.addEventListener('click', function () { chooseAgent(option.getAttribute('data-agent')); });
  });
  document.addEventListener('click', function (event) {
    if (!menu.hidden && !event.target.closest('.picker')) { closeMenu(false); }
  });

  // Selection: one inspector, synced across matrices, tables, paths and findings.
  function mark(key, related) {
    all('.selected,.related').forEach(function (item) { item.classList.remove('selected', 'related'); });
    all('[data-select]').forEach(function (item) {
      if (body.contains(item)) { return; }
      var own = item.getAttribute('data-select');
      if (own === key) { item.classList.add('selected'); }
      else if (related.indexOf(own) >= 0) { item.classList.add('related'); }
    });
  }
  function highlight(entry) {
    all('svg.paths').forEach(function (svg) {
      var mine = Boolean(entry && entry.b && svg.getAttribute('data-agent-svg') === String(entry.a));
      svg.classList.toggle('dim', mine);
      var boxes = mine ? entry.b : [], links = mine ? entry.l : [];
      all('[data-b]', svg).forEach(function (item) {
        item.classList.toggle('hl', boxes.indexOf(Number(item.getAttribute('data-b'))) >= 0);
      });
      all('[data-l]', svg).forEach(function (item) {
        item.classList.toggle('hl', links.indexOf(Number(item.getAttribute('data-l'))) >= 0);
      });
    });
  }
  function clear() {
    mark('', []);
    body.textContent = '';
    body.appendChild(empty.content.cloneNode(true));
    state.sel = '';
    highlight(null);
    document.body.classList.remove('inspecting');
    writeHash();
  }
  function select(key) {
    var template = document.getElementById('t-' + key);
    var entry = view.hl[key];
    if (!template || !entry) { return; }
    if (String(entry.a) !== state.agent) { showAgent(String(entry.a)); }
    state.sel = key;
    mark(key, entry.r || []);
    body.textContent = '';
    body.appendChild(template.content.cloneNode(true));
    body.parentNode.scrollTop = 0;
    highlight(entry);
    document.body.classList.add('inspecting');
    writeHash();
  }

  // Tables: sorting and filter chips.
  all('table[data-sortable]').forEach(function (table) {
    all('th .sort', table).forEach(function (button) {
      button.addEventListener('click', function () {
        var th = button.closest('th');
        var column = Array.prototype.indexOf.call(th.parentNode.children, th);
        var ascending = th.getAttribute('aria-sort') !== 'ascending';
        all('th', table).forEach(function (other) { other.removeAttribute('aria-sort'); });
        th.setAttribute('aria-sort', ascending ? 'ascending' : 'descending');
        var tbody = table.tBodies[0];
        var rows = all('tr[data-row]', tbody);
        rows.sort(function (a, b) {
          var x = a.children[column].getAttribute('data-v'), y = b.children[column].getAttribute('data-v');
          var nx = Number(x), ny = Number(y);
          var order = (x !== '' && y !== '' && !isNaN(nx) && !isNaN(ny)) ? nx - ny : String(x).localeCompare(String(y));
          return ascending ? order : -order;
        });
        rows.forEach(function (row) { tbody.appendChild(row); });
      });
    });
  });
  all('.chips').forEach(function (group) {
    var table = document.getElementById(group.getAttribute('data-for'));
    group.addEventListener('click', function (event) {
      var chip = event.target.closest('.chip');
      if (!chip) { return; }
      chip.setAttribute('aria-pressed', String(chip.getAttribute('aria-pressed') !== 'true'));
      var wanted = all('.chip[aria-pressed=true]', group).map(function (c) { return c.getAttribute('data-filter'); });
      var shown = 0;
      all('tr[data-row]', table).forEach(function (row) {
        var tags = (row.getAttribute('data-tags') || '').split(' ');
        var ok = wanted.every(function (tag) { return tags.indexOf(tag) >= 0; });
        row.hidden = !ok;
        if (ok) { shown += 1; }
      });
      all('tr.empty-row', table).forEach(function (row) { row.hidden = shown > 0; });
    });
  });

  // Clicks and keys.
  document.addEventListener('click', function (event) {
    var target = event.target;
    var tab = target.closest('[role=tab]');
    if (tab) { showTab(tab.getAttribute('data-tab')); return; }
    var go = target.closest('[data-goto]');
    if (go) { showTab(go.getAttribute('data-goto')); window.scrollTo(0, 0); return; }
    var opener = target.closest('[data-open]');
    if (opener) {
      showTab('overview');
      var details = document.getElementById(opener.getAttribute('data-open') + '-' + state.agent);
      if (details) { details.open = true; details.scrollIntoView(); }
      return;
    }
    if (target.closest('#clear')) { clear(); return; }
    var item = target.closest('[data-select]');
    if (item && !target.closest('.sort')) { select(item.getAttribute('data-select')); }
  });
  document.addEventListener('keydown', function (event) {
    var typing = /^(INPUT|TEXTAREA)$/.test(event.target.tagName);
    var item = event.target.closest && event.target.closest('[data-select][tabindex]');
    if (item && !typing && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      select(item.getAttribute('data-select'));
      return;
    }
    if (event.key === 'Escape') {
      if (!menu.hidden) { closeMenu(true); } else if (state.sel) { clear(); }
      return;
    }
    if (typing || event.ctrlKey || event.metaKey || event.altKey) { return; }
    if (event.key === '/') { event.preventDefault(); openMenu(); return; }
    var number = Number(event.key);
    if (number >= 1 && number <= tabs.length) { showTab(tabs[number - 1]); }
  });
  window.addEventListener('beforeprint', function () {
    all('details').forEach(function (details) { details.open = true; });
  });

  // Start from the URL hash: tab, agent, selection, theme.
  var hash = {};
  location.hash.slice(1).split('&').forEach(function (part) {
    var pair = part.split('=');
    if (pair[0]) { hash[pair[0]] = decodeURIComponent(pair[1] || ''); }
  });
  var agent = view.agents.indexOf(hash.agent);
  showAgent(String(agent >= 0 ? agent : 0));
  showTab(hash.tab || 'all');
  clear();
  if (hash.sel) { select(hash.sel); }
  if (hash.theme === 'light') { setTheme('light'); }
}());
"""

_ICON_PATHS = {
    "system": '<path d="M8 2 14.5 13.5h-13Z"/><path d="M8 6.5v3"/><path d="M8 11.6v.1"/>',
    "assumed": (
        '<circle cx="8" cy="8" r="6.25"/>'
        '<path d="M6.2 6.3a1.9 1.9 0 1 1 2.6 1.8c-.5.2-.8.6-.8 1.1v.3"/><path d="M8 11.6v.1"/>'
    ),
    "permission": '<circle cx="8" cy="8" r="6.25"/><path d="m5.4 8.2 1.8 1.8 3.4-3.6"/>',
    "possible": '<circle cx="8" cy="8" r="6.25" stroke-dasharray="2.5 2.1"/>',
    "unused": '<rect x="2.25" y="2.25" width="11.5" height="11.5" rx="2"/>',
    "blocked": '<circle cx="8" cy="8" r="6.25"/><path d="m3.6 12.4 8.8-8.8"/>',
    "check": '<path d="m3 8.5 3.2 3.2L13 4.8"/>',
    "dash": '<path d="M4 8h8"/>',
    "high": '<path d="M3.5 13V9.5M8 13V6.5M12.5 13V3.5"/>',
    "medium": '<path d="M3.5 13V9.5M8 13V6.5M12.5 13v-.1"/>',
    "low": '<path d="M3.5 13V9.5M8 13v-.1M12.5 13v-.1"/>',
    "users": (
        '<circle cx="6" cy="5.5" r="2.25"/><path d="M1.75 13c.4-2.3 2.1-3.5 4.25-3.5s3.85 1.2 4.25 3.5"/>'
        '<path d="M10.5 3.4a2.2 2.2 0 0 1 0 4.2M12 9.7c1.2.5 2 1.6 2.25 3.3"/>'
    ),
    "agent": '<rect x="2.5" y="4.5" width="11" height="9" rx="2"/><path d="M8 4.5V2.25M6 9v.1M10 9v.1"/>',
    "search": '<circle cx="7" cy="7" r="4.25"/><path d="m10.2 10.2 3.3 3.3"/>',
    "chevron": '<path d="m4 6 4 4 4-4"/>',
    "theme": '<circle cx="8" cy="8" r="6.25"/><path d="M8 1.75v12.5M8 4.5a3.5 3.5 0 0 1 0 7"/>',
    "sort": '<path d="m5 6 3-3 3 3M5 10l3 3 3-3"/>',
    "info": '<circle cx="8" cy="8" r="6.25"/><path d="M8 7.25v4.25M8 4.6v.1"/>',
    "close": '<path d="m4 4 8 8M12 4l-8 8"/>',
}
_STATE_ICON = {
    "system": "system",
    "assumed": "assumed",
    "permission": "permission",
    "possible": "possible",
    "unused": "unused",
}


def _icon(name: str) -> str:
    return f'<svg class="ic" viewBox="0 0 16 16" aria-hidden="true">{_ICON_PATHS[name]}</svg>'


def _tag(text: str, intent: str = "neutral", icon: str | None = None) -> str:
    if icon is None:
        return f'<span class="tag plain {intent}">{_e(text)}</span>'
    return f'<span class="tag {intent}">{_icon(icon)}{_e(text)}</span>'


def _state_tag(state: str) -> str:
    info = STATES[state]
    return _tag(info.word, info.intent, _STATE_ICON.get(state))


def _severity_tag(severity: str) -> str:
    icon = severity if severity in ("high", "medium") else "low"
    return _tag(_SEVERITY_WORD[severity], "neutral", icon)


def _term(text: str, key: str | None = None) -> str:
    tip = GLOSSARY[key or text]
    return f'<span class="term" tabindex="0" data-tip="{_e(tip)}">{_e(text)}</span>'


def _card(title: str, sub: str = "", body: str = "", foot: str = "", extra: str = "") -> str:
    """One card anatomy everywhere: title, subtitle, content, optional footer.

    ``title`` is plain text; ``sub``, ``body`` and ``foot`` are HTML.
    """
    head = f"<h2>{_e(title)}</h2>"
    if sub:
        head += f'<p class="sub">{sub}</p>'
    foot_html = f'<footer class="card-foot">{foot}</footer>' if foot else ""
    return (
        f'<section class="card {extra}"><header class="card-head">{head}</header>'
        f'<div class="card-body">{body}</div>{foot_html}</section>'
    )


def _crumbs(items: list[Crumb]) -> str:
    parts = []
    for item in items:
        if item.kind == "api":
            parts.append(f"<code>{_e(item.text)}</code>")
        elif item.kind == "op":
            parts.append(f'<span class="op">{_e(item.text)}</span>')
        else:
            parts.append(f"<span>{_e(item.text)}</span>")
    return '<p class="crumbs">' + '<span class="sep">›</span>'.join(parts) + "</p>"


def _steps(items: list[Crumb]) -> str:
    rows = []
    for item in items:
        where = f'<code class="small">{_e(item.evidence)}</code>' if item.evidence else ""
        text = f"<code>{_e(item.text)}</code>" if item.kind == "api" else _e(item.text)
        rows.append(f"<li>{text}{where}</li>")
    return f'<ol class="steps">{"".join(rows)}</ol>'


def _template(key: str, content: str) -> str:
    return f'<template id="t-{_e(key)}">{content}</template>'


def _goto(tab: str, text: str) -> str:
    return f'<button type="button" class="btn" data-goto="{tab}">{_e(text)}</button>'


def _sortable(table_id: str, headings: list[tuple[str, bool]], rows: list[str], empty: str) -> str:
    """A dense table with sticky, sortable headers. headings: (text, numeric)."""
    head = "".join(
        f'<th class="{"num" if numeric else ""}"><button type="button" class="sort">{_e(text)}'
        f"{_icon('sort')}</button></th>"
        for text, numeric in headings
    )
    hidden = " hidden" if rows else ""
    empty_row = f'<tr class="empty-row"{hidden}><td colspan="{len(headings)}">{_e(empty)}</td></tr>'
    return (
        f'<div class="scroll"><table class="dense" id="{table_id}" data-sortable>'
        f"<thead><tr>{head}</tr></thead><tbody>{''.join(rows)}{empty_row}</tbody></table></div>"
    )


def _td(text: str, value: object = None, cls: str = "", raw: bool = False) -> str:
    shown = text if raw else _e(text)
    sort = _e(value if value is not None else re.sub(r"<[^<>]*>", "", text))
    klass = f' class="{cls}"' if cls else ""
    return f'<td{klass} data-v="{sort}">{shown}</td>'


def _meter(counts: Json, good: bool = False) -> str:
    total = counts["total"] or 1
    width = round(100 * counts["resolved"] / total, 1)
    return (
        f'<svg class="meter{" good" if good else ""}" viewBox="0 0 100 8" preserveAspectRatio="none" '
        'aria-hidden="true"><rect class="track" x="0" y="0" width="100" height="8" rx="2"/>'
        f'<rect class="fill" x="0" y="0" width="{width}" height="8" rx="2"/></svg>'
    )


def _path(points: list[tuple[float, float]]) -> str:
    x0, y0 = points[0]
    parts = [f"M{x0} {y0}"]
    for (x1, y1), (x2, y2) in pairwise(points):
        if y1 == y2:
            parts.append(f"L{x2} {y2}")
        else:
            dx = round((x2 - x1) / 2, 1)
            parts.append(f"C{round(x1 + dx, 1)} {y1} {round(x2 - dx, 1)} {y2} {x2} {y2}")
    return " ".join(parts)


def _count(found: Counts) -> str:
    return f"{found.confirmed}" + (f" (+{found.possible})" if found.possible else "")


class _Page:
    """Collects the inspector templates and highlight sets while sections are written."""

    def __init__(self, report: Json) -> None:
        self.report = report
        self.templates: list[str] = []
        self.highlights: dict[str, Json] = {}

    def item(
        self,
        key: str,
        content: str,
        agent: int,
        boxes: set[int] | None = None,
        links: set[int] | None = None,
        related: list[str] | None = None,
    ) -> None:
        self.templates.append(_template(key, content))
        entry: Json = {"a": agent, "r": sorted(set(related or []))}
        if boxes is not None:
            entry["b"] = sorted(boxes)
            entry["l"] = sorted(links or set())
        self.highlights[key] = entry


def _reason_list(heading: str, reasons: list[str]) -> str:
    items = "".join(f"<li>{_e(r)}</li>" for r in reasons)
    return f'<section><h3>{_e(heading)}</h3><ul class="plain">{items}</ul></section>'


def _apex_lines(attrs: Json, short: str) -> list[str]:
    sharing = str(attrs.get("sharing"))
    declared = "without a sharing keyword" if sharing == "none" else f"{sharing} sharing"
    origin = attrs.get("sharingFrom")
    inherited = (
        f", which takes its sharing from <code>{_e(origin)}</code>"
        if origin and origin != short
        else ""
    )
    modes = [MODE_TEXT[m] for m in attrs.get("effectiveContexts", [])]
    return [
        f"Apex class <code>{_e(short)}</code>, API {_e(attrs.get('apiVersion'))}, "
        f"declared {_e(declared)}{inherited}.",
        f"Runs in: {_e('; '.join(modes))}.",
    ]


class _Agent:
    def __init__(self, page: _Page, report: Json, index: int, agent_id: str) -> None:
        self.page = page
        self.index = index
        self.graph = AgentGraph(report, agent_id, index)
        self.rows = self.graph.rows
        self.diagram = diagram(self.graph)
        self.line = agent_line(self.graph)
        self.findings = sorted(
            (i for i, f in enumerate(report["findings"]) if f["agent"] == agent_id),
            key=lambda i: (
                finding_order(report["findings"][i])[0],
                not confirmed(report["findings"][i]),
                finding_order(report["findings"][i]),
            ),
        )
        self.related: dict[str, set[str]] = {}

    @property
    def label(self) -> str:
        return self.graph.label(self.graph.agent)

    def tab_head(self, tab: str) -> str:
        _, title, question = next(t for t in _TABS if t[0] == tab)
        return (
            f'<header class="tab-head"><h1>{_e(title)}</h1>'
            f'<p class="sub">{_e(question)}</p></header>'
        )

    # ----- relations ---------------------------------------------------------

    def relate(self) -> None:
        """Which cells and findings belong together, both ways, for synced selection."""
        report = self.page.report
        for row in self.rows:
            for cell in row.cells:
                if cell.state == "none":
                    continue
                ids = {e["id"] for e in cell.edges}
                owners = {e["from"] for e in cell.edges}
                for i in self.findings:
                    f = report["findings"][i]
                    edges = {e for p in f["paths"] for e in self.graph.paths[p]["edges"]}
                    subject = f["subject"] == cell.object_id and f["id"].endswith(f":{cell.op}")
                    owner = f["rule"] == "R1" and f["subject"] in owners
                    if subject or owner or (ids & edges and cell.state != "possible"):
                        self.related.setdefault(cell.key, set()).add(f"finding-{i}")
                        self.related.setdefault(f"finding-{i}", set()).add(cell.key)

    def related_list(self, key: str) -> str:
        report = self.page.report
        found = sorted(k for k in self.related.get(key, set()) if k.startswith("finding-"))
        if not found:
            return ""
        buttons = "".join(
            f'<li><button type="button" class="btn minimal" data-select="{k}">'
            f"{_e(report['findings'][int(k.split('-')[1])]['title'])}</button></li>"
            for k in found
        )
        return f'<section><h3>Findings</h3><ul class="plain">{buttons}</ul></section>'

    # ----- inspector content -------------------------------------------------

    def cell_content(self, row: Row, cell: Cell, column: str) -> str:
        graph = self.graph
        name = row.label
        verb = VERBS.get(cell.op, "read")
        sentences = {
            "system": (
                f"The agent can {verb} {name} records in system mode, so the agent user's "
                "permissions don't limit it."
            ),
            "assumed": f"The agent may {verb} {name} records in system mode. {ASSUMPTION_TEXT}",
            "permission": (
                f"The agent can {verb} {name} records in user mode, with the agent user's own "
                "permission."
            ),
            "possible": (
                f"No resolved step does this. A step that couldn't be resolved may {verb} {name} "
                "records with the agent user's permission."
            ),
            "unused": f"The agent user has this permission on {name}, but no step uses it.",
        }
        if cell.object_id == OTHER_OBJECTS:
            sentences["possible"] = (
                f"A step that couldn't be resolved runs in system mode, so it may {verb} records "
                "of objects that can't be listed."
            )
        if cell.op == "V":
            sentences["permission"] = (
                f"View All lets user-mode reads see every {name} record, and a resolved step "
                f"reads {name} in user mode."
            )
            sentences["possible"] = (
                f"View All lets user-mode reads see every {name} record. Only an unresolved "
                f"step may read {name} in user mode."
            )
            sentences["unused"] = (
                f"The agent user has View All on {name}, but no step reads {name} in user mode."
            )
        parts = [
            f'<p class="small">{_e(self.label)} · {_e(column)}</p>',
            f"<h2>{_e(column)} · {_e(name)}</h2>",
            f'<p class="row">{_state_tag(cell.state)}</p>',
            f"<p>{_e(sentences[cell.state])}</p>",
        ]
        if cell.entry is not None:
            parts.append(
                f'<p class="small">Most privileged mode: {_e(MODE_TEXT[cell.entry["mode"]])}. '
                f"Confidence: {_e(CONFIDENCE_TEXT[cell.entry['confidence']])}.</p>"
            )
        for path in cell.paths:
            parts.append(f"<section><h3>Path</h3>{_steps(crumbs(graph, path))}</section>")
        if cell.entry is not None and cell.entry["pathsTruncated"] and cell.paths:
            parts.append('<p class="small">More paths exist. The shortest are shown.</p>')
        if cell.state == "possible":
            reasons = sorted({str(e["reason"]) for e in cell.edges if e.get("reason")})
            if reasons:
                items = "".join(f"<li>{_e(r)}</li>" for r in reasons)
                parts.append(
                    f'<section><h3>Why it is unresolved</h3><ul class="plain">{items}</ul></section>'
                )
        grants = (
            ", ".join(f"<code>{_e(g)}</code>" for g in cell.grants)
            if cell.grants
            else "No permission grants this."
        )
        parts.append(f"<section><h3>Granted by</h3><p>{grants}</p></section>")
        if cell.state in ("system", "assumed") and cell.op == "D":
            parts.append(
                '<p class="small">Removing the Delete permission alone doesn’t stop a '
                "system-mode delete.</p>"
            )
        parts.append(self.related_list(cell.key))
        if cell.edges:
            parts.append(f"<p>{_goto('paths', 'Show on the paths')}</p>")
        return "".join(parts)

    def box_content(self, box: Box) -> str:
        """The inspector content for one paths-view box."""
        parts = [f'<p class="small">{_e(KIND_TEXT.get(box.kind, "Unresolved steps"))}</p>']
        parts.append(f"<h2>{_e(box.full_title)}</h2>")
        if box.full_context:
            parts.append(f'<p class="small">{_e(box.full_context)}</p>')
        for node_id in box.ids:
            lines = self.node_lines(node_id)
            if lines:
                parts.append("".join(f"<p>{line}</p>" for line in lines))
        if box.kind == "unknown":
            reasons = sorted(
                {
                    str(e["reason"])
                    for e in self.graph.edges
                    if e["to"] in box.ids and e.get("reason")
                }
            )
            parts.append(_reason_list("Why", reasons))
        if box.kind in ("flow", "apexClass"):
            parts.append(self.logic_sections(box.ids[0]))
        if box.kind == "object":
            parts.append(self.permission_section(box.ids[0]))
        parts.append(self.finding_buttons(box.ids))
        return "".join(parts)

    def node_lines(self, node_id: str) -> list[str]:
        """Escaped HTML lines that describe one graph node, ending with its source."""
        node = self.graph.nodes[node_id]
        kind = node["type"]
        short = node_id.split(":", 1)[1]
        lines = []
        if kind == "flow":
            lines = self.flow_lines(node_id, short)
        elif kind == "apexClass":
            lines = _apex_lines(node["attrs"], short)
        elif kind == "object":
            lines = [self.object_line(node_id)]
        elif kind == "endpoint":
            lines = [f"Callout endpoint <code>{_e(short)}</code>."]
        if node["source"]:
            lines.append(f'<code class="small">{_e(evidence_text(node["source"]))}</code>')
        return lines

    def flow_lines(self, node_id: str, short: str) -> list[str]:
        node = self.graph.nodes[node_id]
        attrs = node["attrs"]
        run_in = str(attrs.get("runInMode"))
        modes = [MODE_TEXT[m] for m in attrs.get("effectiveContexts", [])]
        lines = [
            f"Flow <code>{_e(short)}</code>: {_e(node['label'])}.",
            f"Run context in metadata: {_e(RUN_IN_MODE_TEXT.get(run_in, run_in))}.",
            f"Runs in: {_e('; '.join(modes) or 'not reached')}.",
        ]
        if node_id in self.graph.assumed:
            lines.append(_e(ASSUMPTION_TEXT))
        return lines

    def object_line(self, node_id: str) -> str:
        row = next((r for r in self.rows if r.object_id == node_id), None)
        states = []
        if row:
            for cell, (_, column) in zip(row.cells, COLUMNS, strict=True):
                if cell.state != "none":
                    states.append(f"{column}: {STATES[cell.state].word}")
        return "Object. " + _e("; ".join(states)) + ("." if states else "")

    def logic_sections(self, node_id: str) -> str:
        """What a Flow or Apex class does in system mode, and what stayed unresolved."""
        graph = self.graph
        parts = []
        ops = owner_operations(graph, node_id)
        if ops:
            parts.append(f"<section><h3>In system mode</h3><p>{_e(join_words(ops))}.</p></section>")
        reasons = sorted(
            {
                str(e["reason"])
                for e in graph.edges
                if e["from"] == node_id and graph.is_unbounded_edge(e)
            }
        )
        if reasons:
            parts.append(_reason_list("Unresolved", reasons))
        return "".join(parts)

    def permission_section(self, object_id: str) -> str:
        rows = permission_rows(self.graph, object_id)
        if not rows:
            return ""
        items = "".join(
            f"<li><strong>{_e(r.label)}</strong>: "
            f"{_e(PERMISSION_STATES[r.status].word)}. "
            f'<span class="small">{_e(PERMISSION_STATES[r.status].detail)}.</span></li>'
            for r in rows
        )
        return (
            f'<section><h3>The agent user’s permission</h3><ul class="plain">{items}</ul></section>'
        )

    def finding_buttons(self, ids: list[str]) -> str:
        findings = [i for i in self.findings if self.page.report["findings"][i]["subject"] in ids]
        if not findings:
            return ""
        buttons = "".join(
            f'<li><button type="button" class="btn minimal" data-select="finding-{i}">'
            f"{_e(self.page.report['findings'][i]['title'])}</button></li>"
            for i in findings
        )
        return f'<section><h3>Findings</h3><ul class="plain">{buttons}</ul></section>'

    def mode_tag(self, f: Json) -> str:
        """The finding's mode. Red only for confirmed system mode."""
        if not confirmed(f):
            return ""
        if f["dependsOn"]:
            return _state_tag("assumed")
        modes = {self.graph.paths[p]["mode"] for p in f["paths"]}
        return _state_tag("system") if modes - {"user"} else _state_tag("permission")

    def finding_content(self, i: int) -> str:
        report = self.page.report
        graph = self.graph
        f = report["findings"][i]
        if confirmed(f):
            tags = _severity_tag(f["severity"]) + self.mode_tag(f)
        else:
            tags = _tag("Needs analysis", "possible", "possible")
        parts = [
            f'<p class="small">{_e(f["rule"])} · {_e(RULE_NAMES[f["rule"]])}</p>',
            f"<h2>{_e(f['title'])}</h2>",
            f'<p class="row">{tags}</p>',
            f"<p>{_e(f['explanation'])}</p>",
        ]
        if f["dependsOn"]:
            parts.append(f'<p class="small">{_e(ASSUMPTION_TEXT)}</p>')
        for path_id in f["paths"]:
            steps = _steps(crumbs(graph, graph.paths[path_id]))
            parts.append(f"<section><h3>Path</h3>{steps}</section>")
        if f["grantedBy"]:
            names = ", ".join(f"<code>{_e(g)}</code>" for g in f["grantedBy"])
            parts.append(f"<section><h3>Also granted by</h3><p>{names}</p></section>")
        parts.append(f"<section><h3>Fix</h3><p>{_e(f['fix']['summary'])}</p></section>")
        parts.append(
            f'<p class="small">Confidence: {_e(CONFIDENCE_TEXT[f["confidence"]])}.</p>'
            f"<p>{_goto('paths', 'Show on the paths')}</p>"
        )
        return "".join(parts)

    # ----- registration ------------------------------------------------------

    def box_key(self, box: Box) -> str:
        return f"node-{self.index}-{box.index}"

    def register(self) -> None:
        d = self.diagram
        self.relate()
        for row in self.rows:
            for cell, (_, column) in zip(row.cells, COLUMNS, strict=True):
                if cell.state == "none":
                    continue
                boxes, links = d.for_edges([e["id"] for e in cell.edges])
                if cell.object_id in d.box_of:
                    object_box = d.box_of[cell.object_id]
                    boxes.add(object_box)
                    if object_box in d.permission_of:
                        boxes.add(d.permission_of[object_box])
                self.page.item(
                    cell.key,
                    self.cell_content(row, cell, column),
                    self.index,
                    boxes,
                    links,
                    sorted(self.related.get(cell.key, set())),
                )
        for box in d.boxes:
            if box.kind == "permission":
                continue
            boxes, links = d.through(box.index)
            related = [
                c.key
                for r in self.rows
                if r.object_id in box.ids
                for c in r.cells
                if c.state != "none"
            ]
            self.page.item(
                self.box_key(box), self.box_content(box), self.index, boxes, links, related
            )
        for i in self.findings:
            boxes = set()
            links = set()
            for path_id in self.page.report["findings"][i]["paths"]:
                more_boxes, more_links = d.for_path(self.graph.paths[path_id]["edges"])
                boxes |= more_boxes
                links |= more_links
            self.page.item(
                f"finding-{i}",
                self.finding_content(i),
                self.index,
                boxes,
                links,
                sorted(self.related.get(f"finding-{i}", set())),
            )

    # ----- Overview ----------------------------------------------------------

    def overview(self) -> str:
        sentences, unresolved, complete, intent = headline(self.graph)
        lines = "".join(f'<p class="lead">{_e(s)}</p>' for s in sentences)
        mark = _icon("check" if complete else "possible")
        callout = (
            f'<section class="card callout {intent}"><div class="card-body">{lines}</div>'
            f'<footer class="card-foot"><span class="small row">{mark}{_e(unresolved)}</span>'
            '<span class="spacer"></span>'
            '<button type="button" class="btn minimal" data-goto="findings">See what to fix</button>'
            "</footer></section>"
        )
        return (
            self.tab_head("overview")
            + callout
            + self.facts()
            + self.matrix_card()
            + self.identity()
            + _caveats(self.page.report, self.index)
        )

    def facts(self) -> str:
        coverage = self.graph.entry["summary"]["coverage"]
        line = self.line
        cards = []
        for title, found in (
            ("Can delete", line.delete),
            ("Can create or edit", line.write),
            ("Can read", line.read),
        ):
            more = f" <span>+{found.possible} possible</span>" if found.possible else ""
            noun = "object" if found.confirmed == 1 else "objects"
            cards.append(
                _card(
                    title,
                    "confirmed by a resolved step",
                    f'<div class="value">{found.confirmed} <span>{noun}</span>{more}</div>',
                )
            )
        cards.append(
            _card(
                "Steps resolved",
                "of the steps the agent can reach",
                f'<div class="value">{coverage["resolved"]} <span>of {coverage["total"]}</span>'
                f"</div>{_meter(coverage)}",
            )
        )
        return f'<div class="facts">{"".join(cards)}</div>'

    def matrix_card(self) -> str:
        head = "".join(
            f"<th>{_term(column) if column == 'View All' else _e(column)}</th>"
            for _, column in COLUMNS
        )
        rows = []
        for row in self.rows:
            cells = []
            for cell, (_, column) in zip(row.cells, COLUMNS, strict=True):
                if cell.state == "none":
                    cells.append(
                        f'<td><span class="cell empty" role="img" aria-label="{_e(row.label)}, '
                        f'{_e(column)}: no access">—</span></td>'
                    )
                    continue
                info = STATES[cell.state]
                label = f"{row.label}, {column}: {info.word}, {info.detail}"
                cells.append(
                    f'<td><button type="button" class="cell s-{cell.state}" '
                    f'data-select="{_e(cell.key)}" aria-label="{_e(label)}">'
                    f"{_icon(_STATE_ICON[cell.state])}{_e(info.word)}</button></td>"
                )
            api = row.object_id.removeprefix("object:")
            note = (
                ""
                if row.object_id == OTHER_OBJECTS or api == row.label
                else f'<div class="small mono">{_e(api)}</div>'
            )
            rows.append(f'<tr><td class="obj">{_e(row.label)}{note}</td>{"".join(cells)}</tr>')
        body = (
            f'<table class="matrix"><thead><tr><th class="obj">Object</th>{head}</tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
        return _card(
            "Access by object",
            f"The most privileged way the agent does each operation, in {_term('system mode')} "
            f"or {_term('user mode')}. Select a cell for its paths.",
            body,
            _legend(("system", "assumed", "permission", "possible", "unused")),
        )

    def identity(self) -> str:
        graph = self.graph
        attrs = graph.identity["attrs"]
        sets = attrs.get("permissionSets", [])
        version = graph.entry.get("activeVersion") or "no active version"
        kind = IDENTITY_TEXT.get(attrs.get("identityKind"), "Unknown identity")
        snapshot = self.page.report["snapshot"]
        source = (
            "built from local files" if snapshot["source"] == "local" else "extracted from an org"
        )
        set_tags = " ".join(_tag(s) for s in sets) or _tag("none found")
        body = (
            '<dl class="kv">'
            f"<dt>Runs as</dt><dd>{_e(kind)}: <code>{_e(attrs.get('username') or '')}</code></dd>"
            f"<dt>Permission {'set' if len(sets) == 1 else 'sets'}</dt><dd>{set_tags}</dd>"
            "</dl>"
        )
        foot = (
            f'<span class="small">Snapshot <span class="mono">{_e(snapshot["contentHash"][:19])}…'
            f"</span> · {_e(source)} · API {_e(snapshot['apiVersion'])} · report date "
            f"{_e(self.page.report['run']['asOf'])}</span>"
        )
        return _card(f"Identity: {self.label}", _e(f"Service Agent · {version} active"), body, foot)

    # ----- Access ------------------------------------------------------------

    def access(self) -> str:
        rows = []
        for row in self.rows:
            for cell, (_, column) in zip(row.cells, COLUMNS, strict=True):
                if cell.state == "none":
                    continue
                tags = []
                if cell.state in ("system", "assumed"):
                    tags.append("system")
                if cell.state in ("system", "assumed", "permission"):
                    tags.append("confirmed")
                grants = ", ".join(cell.grants) or "—"
                rows.append(
                    f'<tr data-row data-select="{_e(cell.key)}" data-tags="{" ".join(tags)}">'
                    + _td(row.label)
                    + _td(column)
                    + _td(_state_tag(cell.state), _STATE_RANK.index(cell.state), raw=True)
                    + _td(self.through(cell), raw=True)
                    + _td(str(len(cell.edges)), len(cell.edges), "num")
                    + _td(grants, cls="mono")
                    + "</tr>"
                )
        chips = (
            f'<div class="chips" data-for="access-table-{self.index}" aria-label="Filters">'
            '<button type="button" class="chip" data-filter="system" aria-pressed="false">'
            f"{_icon('system')}System mode only</button>"
            '<button type="button" class="chip" data-filter="confirmed" aria-pressed="false">'
            f"{_icon('check')}Confirmed only</button></div>"
        )
        table = _sortable(
            f"access-table-{self.index}",
            [
                ("Object", False),
                ("Access", False),
                ("State", False),
                ("Through", False),
                ("Steps", True),
                ("Granted by", False),
            ],
            rows,
            "No access matches these filters.",
        )
        return self.tab_head("access") + _card(
            "Every access",
            "One row per object and access. Select a row for its paths, evidence and fix.",
            chips + table,
        )

    def through(self, cell: Cell) -> str:
        if cell.state == "unused":
            return '<span class="muted">No step uses it</span>'
        owners = sorted({e["from"] for e in cell.edges})
        if cell.state == "possible":
            return _e(plural(len(owners), "unresolved step")) if owners else "—"
        names = [f"<code>{_e(o.split(':', 1)[1])}</code>" for o in owners]
        if len(names) > 2:
            return ", ".join(names[:2]) + _e(f", +{len(names) - 2}")
        return ", ".join(names) or "—"

    # ----- Paths -------------------------------------------------------------

    def paths(self) -> str:
        d = self.diagram
        if d.too_large:
            return self.tab_head("paths") + _card(
                "Logic, data and permission",
                _e(
                    "This agent's paths are too large to draw: the diagram would need "
                    f"{d.too_large} boxes and waypoints. The Access and Findings tabs list "
                    "every path, with its steps."
                ),
                "",
                "",
                "",
            )
        hidden = (
            f" {plural(d.hidden_logic, 'class or Flow', 'classes and Flows')} that touch no data "
            f"{'is' if d.hidden_logic == 1 else 'are'} hidden."
            if d.hidden_logic
            else ""
        )
        legend = "".join(
            f'<span><svg class="line" viewBox="0 0 32 12" aria-hidden="true">'
            f'<path class="link {s}" d="M1 6h30"/></svg>{_e(text)}</span>'
            for s, text in (
                ("system", "System mode"),
                ("assumed", "System mode, unverified"),
                ("user", "User mode"),
                ("possible", "Unresolved"),
                ("structure", "Calls"),
            )
        )
        explainer = (
            "Agent Builder shows which actions exist. This view shows what they do to data, in "
            "which mode, and whether permissions actually limit them."
        )
        return self.tab_head("paths") + _card(
            "Logic, data and permission",
            _e(explainer)
            + _e(" Each box names its topic and action; select one to follow its paths." + hidden),
            f'<div class="canvas">{self.svg()}</div>',
            f'<div class="legend">{legend}</div>',
            "flush",
        )

    def svg(self) -> str:
        d = self.diagram
        parts = [
            (
                f'<svg class="paths" data-agent-svg="{self.index}" width="{d.width}" '
                f'height="{d.height}" viewBox="0 0 {d.width} {d.height}" role="group" '
                f'aria-label="Path diagram of {_e(self.label)}">'
            )
        ]
        for x, _, title in d.columns:
            if title:
                parts.append(f'<text class="col-title" x="{x}" y="24">{_e(title.upper())}</text>')
        for style in _LINK_DRAW_ORDER:
            for link in d.links:
                if link.style == style:
                    parts.append(
                        f'<path class="link {style}" data-l="{link.index}" d="{_path(link.points)}"/>'
                    )
        for object_index, permission_index in sorted(d.permission_of.items()):
            source, target = d.boxes[object_index], d.boxes[permission_index]
            y = round(source.y + source.h / 2, 1)
            parts.append(f'<path class="tie" d="M{source.x + source.w} {y}H{target.x}"/>')
        for box in d.boxes:
            parts.append(
                self.permission_svg(box) if box.kind == "permission" else self.box_svg(box)
            )
        for link in d.links:
            if link.label:
                x, y, w, h = link.label
                parts.append(
                    f'<g class="oplabel {link.style}" data-l="{link.index}"><rect x="{x}" y="{y}" '
                    f'width="{w}" height="{h}" rx="3"/><text x="{round(x + w / 2, 1)}" '
                    f'y="{round(y + h - 6, 1)}" text-anchor="middle">{_e(link.words)}</text></g>'
                )
        parts.append("</svg>")
        return "".join(parts)

    def box_svg(self, box: Box) -> str:
        classes = " ".join(["box", box.kind] + (["dashed"] if box.dashed else []))
        x = box.x + 12
        mid = box.y + box.h / 2
        if box.context and box.tag:
            context_y, title_y, sub_y = mid - 22, mid - 5, mid + 12
        elif box.context:
            context_y, title_y, sub_y = mid - 10, mid + 7, mid + 24
        else:
            context_y, title_y, sub_y = 0.0, mid - 2, mid + 16
        described = " · ".join(
            p
            for p in (box.full_context, box.full_title, box.subtitle, TAG_TEXT if box.tag else "")
            if p
        )
        parts = [
            (
                f'<g class="{classes}" data-select="{self.box_key(box)}" data-b="{box.index}" '
                f'tabindex="0" role="button" aria-label="{_e(described)}"><title>{_e(described)}</title>'
                f'<rect class="frame" x="{box.x}" y="{box.y}" width="{box.w}" height="{box.h}" rx="3"/>'
            )
        ]
        if box.context:
            parts.append(
                f'<text class="c" x="{x}" y="{round(context_y, 1)}">{_e(box.context)}</text>'
            )
        parts.append(f'<text class="t" x="{x}" y="{round(title_y, 1)}">{_e(box.title)}</text>')
        if box.tag:
            width = round(tag_width(), 1)
            tag_x = x
            tag_y = sub_y + 19 if box.context else sub_y
            parts.append(
                f'<rect class="tagbg" x="{tag_x}" y="{round(tag_y - 12, 1)}" width="{width}" '
                f'height="16" rx="3"/><text class="tagtx" x="{round(tag_x + 6, 1)}" '
                f'y="{round(tag_y, 1)}">{_e(TAG_TEXT)}</text>'
            )
        if box.subtitle:
            parts.append(f'<text class="s" x="{x}" y="{round(sub_y, 1)}">{_e(box.subtitle)}</text>')
        parts.append("</g>")
        return "".join(parts)

    def permission_svg(self, box: Box) -> str:
        """One object's permissions: each operation and what the permission does for it."""
        described = "; ".join(f"{r.label}: {PERMISSION_STATES[r.status].word}" for r in box.rows)
        parts = [
            (
                f'<g class="box perm" data-b="{box.index}" role="img" '
                f'aria-label="The agent user’s permission. {_e(described)}">'
                f'<rect class="frame" x="{box.x}" y="{box.y}" width="{box.w}" height="{box.h}" rx="3"/>'
            )
        ]
        y = box.y + 8
        for number, row in enumerate(box.rows):
            info = PERMISSION_STATES[row.status]
            first = round(y + 16, 1)
            if number:
                parts.append(f'<path class="rule" d="M{box.x + 8} {y}H{box.x + box.w - 8}"/>')
            parts.append(f'<text class="op" x="{box.x + 12}" y="{first}">{_e(row.label)}</text>')
            parts.append(
                f'<svg class="sic {info.intent}" x="{box.x + PERMISSION_TEXT_X - 22}" '
                f'y="{round(first - 12, 1)}" width="16" height="16" viewBox="0 0 16 16" '
                f'aria-hidden="true">{_ICON_PATHS[PERMISSION_ICON[row.status]]}</svg>'
            )
            for offset, text in enumerate(row.lines):
                parts.append(
                    f'<text class="st {info.intent}" x="{box.x + PERMISSION_TEXT_X}" '
                    f'y="{round(first + offset * LINE_H, 1)}">{_e(text)}</text>'
                )
            y += ROW_H + LINE_H * (len(row.lines) - 1)
        parts.append("</g>")
        return "".join(parts)

    # ----- Findings ----------------------------------------------------------

    def findings_tab(self) -> str:
        report = self.page.report
        known = [i for i in self.findings if confirmed(report["findings"][i])]
        unknown = [i for i in self.findings if not confirmed(report["findings"][i])]
        cards = []
        for i in known:
            f = report["findings"][i]
            items = crumbs(self.graph, self.graph.paths[f["paths"][0]])
            evidence = [c.evidence for c in items if c.evidence]
            tags = (
                _severity_tag(f["severity"])
                + self.mode_tag(f)
                + f'<span class="small">{_e(f["rule"])} · {_e(RULE_NAMES[f["rule"]])}</span>'
            )
            assumption = f'<p class="small">{_e(ASSUMPTION_TEXT)}</p>' if f["dependsOn"] else ""
            label = f"{_SEVERITY_WORD[f['severity']]}: {f['title']}"
            cards.append(
                f'<section class="card finding" data-select="finding-{i}" tabindex="0" '
                f'role="button" aria-label="{_e(label)}">'
                f'<header class="card-head"><p class="row">{tags}</p><h2>{_e(f["title"])}</h2></header>'
                f'<div class="card-body">{_crumbs(items)}'
                f'<p class="small">Evidence: <code>{_e(evidence[-1] if evidence else "none")}</code></p>'
                f"<p><strong>Fix:</strong> {_e(f['fix']['summary'])}</p>{assumption}</div></section>"
            )
        coverage = self.graph.entry["summary"]["coverage"]
        if not cards:
            evaluated = join_words(list(report["scope"]["rulesEvaluated"]))
            cards.append(
                '<section class="card"><div class="empty-state">No confirmed findings from rules '
                f"{_e(evaluated)}. {coverage['resolved']} of {coverage['total']} steps analyzed."
                "</div></section>"
            )
        rows = []
        for i in unknown:
            f = report["findings"][i]
            node = self.graph.nodes[f["subject"]]
            reasons = sorted(
                {
                    str(e["reason"])
                    for e in self.graph.edges
                    if e["from"] == f["subject"] and self.graph.is_unbounded_edge(e)
                }
            )
            rows.append(
                f'<tr data-row data-select="finding-{i}">'
                + _td(f["subject"].split(":", 1)[1], cls="mono")
                + _td(str(KIND_TEXT.get(node["type"], node["type"])))
                + _td(str(node["attrs"].get("apiVersion") or "—"), cls="num")
                + _td("; ".join(reasons) or str(f["explanation"]))
                + "</tr>"
            )
        needs = ""
        if rows:
            table = _sortable(
                f"needs-table-{self.index}",
                [("Name", False), ("Kind", False), ("API version", True), ("Why", False)],
                rows,
                "Nothing needs analysis.",
            )
            needs = (
                f'<details class="card"><summary>Needs analysis ({len(rows)})<span class="small">'
                "Steps that couldn’t be resolved. Select one for the full reason.</span>"
                f'</summary><div class="card-body">{table}</div></details>'
            )
        title = f'<p class="section-title">Confirmed ({len(known)}), most severe first</p>'
        return self.tab_head("findings") + title + "".join(cards) + needs

    # ----- Coverage ----------------------------------------------------------

    def coverage(self) -> str:
        counts = self.graph.entry["summary"]["coverage"]
        rows = []
        for u in self.graph.unresolved():
            base = u["site"].split("#")[0]
            box = self.diagram.box_of.get(base)
            select = (
                f' data-select="{self.box_key(self.diagram.boxes[box])}"' if box is not None else ""
            )
            rows.append(
                f"<tr data-row{select}>"
                + _td(site_text(self.graph.nodes, base))
                + _td(u["reason"], cls="wrap")
                + _td(f"{u['file']}:{u['line']}", cls="mono")
                + "</tr>"
            )
        percent = 100 * counts["resolved"] // counts["total"] if counts["total"] else 100
        summary = _card(
            "Steps resolved",
            "Each query, change, callout and call the agent can reach counts as one step.",
            f'<div class="value">{counts["resolved"]} <span>of {counts["total"]} ({percent}%)'
            f"</span></div>{_meter(counts, good=True)}",
        )
        table = _sortable(
            f"unresolved-table-{self.index}",
            [("Step", False), ("Why", False), ("Evidence", False)],
            rows,
            f"Nothing unresolved: all {counts['total']} steps were analyzed.",
        )
        unresolved = _card(
            f"Unresolved ({len(rows)})",
            f"Each {_term('unresolved step')} counts as able to reach any object. The reason "
            "names the cause and the line.",
            table,
        )
        return self.tab_head("coverage") + summary + unresolved + _rules(self.page.report)


class _Org:
    """The All agents tab: every agent at once."""

    def __init__(self, page: _Page, report: Json, agents: list[_Agent]) -> None:
        self.page = page
        self.report = report
        self.agents = agents
        self.lines: list[AgentLine] = [a.line for a in agents]
        self.shared = shared_users(self.lines)

    def register(self) -> None:
        for agent in self.agents:
            self.page.item(f"agent-{agent.index}", self.agent_content(agent), agent.index)

    def agent_content(self, agent: _Agent) -> str:
        sentences, unresolved, _, _ = headline(agent.graph)
        lead = "".join(f"<p>{_e(s)}</p>" for s in sentences)
        return (
            '<p class="small">Agent</p>'
            f"<h2>{_e(agent.label)}</h2>"
            f'<p class="small">Runs as <code>{_e(agent.line.username)}</code></p>'
            f'{lead}<p class="small">{_e(unresolved)}</p>'
            f"<p>{_goto('overview', 'Open this agent')}</p>"
        )

    def section(self) -> str:
        head = (
            '<header class="tab-head"><h1>All agents</h1>'
            '<p class="sub">Which agents can change what?</p></header>'
        )
        return (
            head
            + self.facts()
            + self.combined()
            + self.shared_callout()
            + self.table()
            + self.not_analyzed()
        )

    def facts(self) -> str:
        deletable: dict[str, list[str]] = {}
        for agent in self.agents:
            for row in agent.rows:
                cell = next(c for c in row.cells if c.op == "D")
                if row.object_id != OTHER_OBJECTS and cell.state in (
                    "system",
                    "assumed",
                    "permission",
                ):
                    deletable.setdefault(row.label, []).append(agent.label)
        system_agents = [a for a in self.agents if a.line.system_steps]
        total = len(self.report["agents"])
        analyzed = len(self.agents)
        names = join_words(sorted(deletable)) or "none"
        shared_agents = sum(len(g) for g in self.shared.values())
        not_analyzed = f", {total - analyzed} not analyzed" if total > analyzed else ""
        cards = [
            _card(
                "Deletable objects",
                _e(f"by any agent, confirmed: {names}"),
                f'<div class="value">{len(deletable)}</div>',
            ),
            _card(
                "Agents in system mode",
                "confirmed, bypassing permissions",
                f'<div class="value">{len(system_agents)} <span>of {analyzed}</span></div>',
            ),
            _card(
                "Shared agent users",
                _e(
                    f"{plural(shared_agents, 'agent')} share a user"
                    if self.shared
                    else "every agent has its own user"
                ),
                f'<div class="value">{len(self.shared)}</div>',
            ),
            _card(
                "Agents",
                _e(f"{analyzed} analyzed{not_analyzed}"),
                f'<div class="value">{total}</div>',
            ),
        ]
        return f'<div class="facts">{"".join(cards)}</div>'

    def shared_callout(self) -> str:
        if not self.shared:
            return ""
        items = []
        for group in self.shared.values():
            names = join_words([a.graph.label(a.graph.agent) for a in group])
            items.append(f"<li><code>{_e(group[0].username)}</code>: {_e(names)}</li>")
        body = (
            "<p>These agents run as the same user. Each can do whatever that user’s "
            "permissions allow, so a grant added for one agent widens the others.</p>"
            f'<ul class="plain">{"".join(items)}</ul>'
        )
        return (
            '<section class="card callout primary"><header class="card-head">'
            f'<h2 class="row">{_icon("users")}Shared agent users</h2></header>'
            f'<div class="card-body">{body}</div></section>'
        )

    def table(self) -> str:
        rows = []
        for agent in sorted(self.agents, key=lambda a: (a.line.danger, a.label.lower())):
            line = agent.line
            coverage = agent.graph.entry["summary"]["coverage"]
            percent = 100 * coverage["resolved"] // coverage["total"] if coverage["total"] else 100
            shared = " " + _tag("shared", "neutral", "users") if line.user_id in self.shared else ""
            runs_as = f"<code>{_e(line.username)}</code>{shared}"
            rows.append(
                f'<tr data-row data-select="agent-{agent.index}">'
                + _td(agent.label)
                + _td(runs_as, line.username, raw=True)
                + _td(_count(line.delete), line.delete.confirmed, "num")
                + _td(_count(line.write), line.write.confirmed, "num")
                + _td(_count(line.read), line.read.confirmed, "num")
                + _td(
                    f"{line.system_steps}"
                    + (f" (+{line.unverified_steps} unverified)" if line.unverified_steps else ""),
                    line.system_steps,
                    "num",
                )
                + _td(f"{coverage['resolved']} of {coverage['total']} ({percent}%)", percent, "num")
                + "</tr>"
            )
        table = _sortable(
            "agents-table",
            [
                ("Agent", False),
                ("Runs as", False),
                ("Delete", True),
                ("Create or edit", True),
                ("Read", True),
                ("System-mode steps", True),
                ("Steps resolved", True),
            ],
            rows,
            "No agent was analyzed.",
        )
        return _card(
            "Agents, worst first",
            "Objects each agent can delete, change and read, confirmed by a resolved step; "
            "possible ones in brackets. Select a column to sort, a row for a summary.",
            table,
        )

    def combined(self) -> str:
        objects: dict[str, str] = {}
        for agent in self.agents:
            for row in agent.rows:
                objects.setdefault(row.object_id, row.label)
        order = sorted(objects, key=lambda o: (o == OTHER_OBJECTS, objects[o].lower(), o))
        head = "".join(f"<th>{_e(a.label)}</th>" for a in self.agents)
        rows = []
        for object_id in order:
            cells = []
            for agent in self.agents:
                found = next((r for r in agent.rows if r.object_id == object_id), None)
                cell = worst_cell(found) if found else None
                if cell is None:
                    cells.append(
                        f'<td><span class="cell empty" role="img" aria-label="'
                        f'{_e(objects[object_id])}, {_e(agent.label)}: no access">—</span></td>'
                    )
                    continue
                info = STATES[cell.state]
                word = OP_LABELS[cell.op]
                label = f"{objects[object_id]}, {agent.label}: {word}, {info.word}, {info.detail}"
                cells.append(
                    f'<td><button type="button" class="cell s-{cell.state}" '
                    f'data-select="{_e(cell.key)}" aria-label="{_e(label)}">'
                    f"{_icon(_STATE_ICON[cell.state])}{_e(word)}"
                    f'<span class="small">{_e(info.word)}</span></button></td>'
                )
            rows.append(f'<tr><td class="obj">{_e(objects[object_id])}</td>{"".join(cells)}</tr>')
        body = (
            f'<table class="matrix"><thead><tr><th class="obj">Object</th>{head}</tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>"
        )
        return _card(
            "What each agent can do to each object",
            "The most dangerous operation per agent: Delete, then Edit, Create and Read. "
            "Select a cell for why.",
            body,
            _legend(("system", "assumed", "permission", "possible")),
        )

    def not_analyzed(self) -> str:
        missing = [a for a in self.report["agents"] if not a["analyzed"]]
        if not missing:
            return ""
        items = "".join(
            f"<li><code>{_e(a['id'].split(':', 1)[1])}</code>: {_e(a['notAnalyzedReason'])}</li>"
            for a in missing
        )
        return _card(
            "Not analyzed",
            "These agents are listed, not analyzed.",
            f'<ul class="plain">{items}</ul>',
        )


def _legend(states: tuple[str, ...]) -> str:
    items = "".join(
        f"<span>{_icon(_STATE_ICON[s])}<strong>{_e(STATES[s].word)}</strong>"
        f"{_e(STATES[s].detail)}</span>"
        for s in states
    )
    return f'<div class="legend">{items}</div>'


def _rules(report: Json) -> str:
    scope = report["scope"]
    rows = []
    for rule, name in RULE_NAMES.items():
        on = rule in scope["rulesEvaluated"]
        status = (
            _tag("Evaluated", "success", "check")
            if on
            else _tag("Not evaluated yet", "neutral", "dash")
        )
        rows.append(f"<tr data-row>{_td(rule)}{_td(name)}{_td(status, int(on), raw=True)}</tr>")
    return _card(
        "Rules",
        "A rule that isn’t evaluated yet reports nothing. That doesn’t mean nothing is there.",
        _sortable(
            "rules-table", [("Rule", False), ("Checks for", False), ("Status", False)], rows, ""
        ),
    )


def _caveats(report: Json, index: int) -> str:
    scope = report["scope"]
    items = [_e(n) for n in scope["notes"]]
    for name, value in sorted(scope["assumptions"].items()):
        if name == "AGENT_RUNTIME_CONTEXT":
            items.append(f"{_e(ASSUMPTION_TEXT)} Source: {_e(value['source'])}.")
        else:
            status = "verified" if value["verified"] else "not verified"
            items.append(f"Assumption {_e(name)}: {_e(value['value'])} ({_e(status)}).")
    items += [f"Warning: {_e(w['message'])}." for w in report["warnings"]]
    for item in scope["notAnalyzed"]:
        name = item["agent"].split(":", 1)[1]
        items.append(f"Agent <code>{_e(name)}</code> not analyzed: {_e(item['reason'])}.")
    for item in scope["inactive"]:
        version = f" {item['version']}" if item["version"] else ""
        name = item["agent"].split(":", 1)[1]
        items.append(f"<code>{_e(name)}</code>{_e(version)}: {_e(item['reason'])}.")
    rules = ", ".join(f"{r} {RULE_NAMES[r].lower()}" for r in scope["rulesNotEvaluated"])
    if rules:
        items.append(f"Rules not evaluated yet: {_e(rules)}.")
    lines = "".join(f"<li>{i}</li>" for i in items)
    return (
        f'<details class="card" id="caveats-{index}"><summary>What this report doesn’t cover'
        f'<span class="small">{len(items)} notes</span></summary>'
        f'<div class="card-body"><ul class="plain">{lines}</ul></div></details>'
    )


def _banner(report: Json) -> str:
    scope = report["scope"]
    counts = report["coverage"]["overall"]
    parts = [f"Rules {join_words(list(scope['rulesEvaluated']))} only"]
    parts.append(f"{counts['resolved']} of {counts['total']} steps resolved")
    if report["snapshot"]["source"] == "local":
        parts.append("snapshot built from local files")
    return (
        '<section class="card callout"><div class="card-body row">'
        f'{_icon("info")}<span class="small">{_e(" · ".join(parts))}</span>'
        '<span class="spacer"></span><button type="button" class="btn minimal" data-open="caveats">'
        "What this report doesn’t cover</button></div></section>"
    )


def _glossary() -> str:
    items = "".join(
        f"<div><dt>{_e(term[0].upper() + term[1:])}</dt><dd>{_e(text)}</dd></div>"
        for term, text in GLOSSARY.items()
    )
    return f'<dl class="glossary">{items}</dl>'


def render(report: Json) -> str:
    """The self-contained HTML report for one scan report."""
    page = _Page(report)
    analyzed = [a for a in report["agents"] if a["analyzed"]]
    agents = [_Agent(page, report, i, a["id"]) for i, a in enumerate(analyzed)]
    for agent in agents:
        agent.register()
    org = _Org(page, report, agents)
    org.register()

    def per_agent(write: Callable[[_Agent], str]) -> str:
        if not agents:
            return '<section class="card"><div class="empty-state">No agent was analyzed.</div></section>'
        return "".join(
            f'<div class="agent-view" data-agent-view="{a.index}">{write(a)}</div>' for a in agents
        )

    options = "".join(
        f'<li role="option" data-agent="{a.index}" data-label="{_e(a.label)}" aria-selected="false">'
        f"<span>{_e(a.label)}</span>"
        f'<span class="small">{_e(a.graph.entry.get("activeVersion") or "")}</span></li>'
        for a in agents
    )
    first = agents[0].label if agents else "No agent"
    picker = (
        '<div class="picker"><button type="button" class="btn" id="agent-button" '
        'aria-haspopup="listbox" aria-expanded="false" aria-label="Choose an agent (shortcut /)">'
        f'<span class="row">{_icon("agent")}<span id="agent-name">{_e(first)}</span></span>'
        f"{_icon('chevron')}</button>"
        '<div class="menu" id="agent-menu" hidden><label class="search">'
        f'{_icon("search")}<input id="agent-search" type="search" placeholder="Search agents" '
        'aria-label="Search agents" autocomplete="off"></label>'
        f'<ul role="listbox" id="agent-list" aria-label="Agents">{options}</ul>'
        '<p class="small empty-state" id="agent-none" hidden>No agent matches.</p></div></div>'
    )
    tabs = "".join(
        f'<button type="button" class="tab" role="tab" id="tab-{key}" data-tab="{key}" '
        f'aria-controls="panel-{key}" aria-selected="false">{_e(name)}'
        f'<span class="kbd" aria-hidden="true">{n}</span></button>'
        for n, (key, name, _) in enumerate(_TABS, start=1)
    )
    panels = {
        "all": org.section() + _banner(report),
        "overview": per_agent(_Agent.overview),
        "access": per_agent(_Agent.access),
        "paths": per_agent(_Agent.paths),
        "findings": per_agent(_Agent.findings_tab),
        "coverage": per_agent(_Agent.coverage),
    }
    main = "".join(
        f'<section role="tabpanel" id="panel-{key}" aria-labelledby="tab-{key}">{panels[key]}</section>'
        for key, _, _ in _TABS
    )
    empty = _template(
        "empty",
        '<p class="muted">Select a cell, an agent, a box in the paths or a finding. Its paths, '
        "evidence and fix appear here.</p>"
        '<p class="small">Keys: 1–6 switch tabs, / searches agents, Esc clears the '
        "selection.</p>",
    )
    nav = (
        '<nav class="nav" aria-label="Report"><div class="bar top">'
        f'<span class="brand">Agentforce blast radius</span>{picker}<span class="spacer"></span>'
        '<button type="button" class="btn" id="theme" aria-pressed="false">'
        f'{_icon("theme")}<span id="theme-label">Light theme</span></button></div>'
        f'<div class="bar tabs" role="tablist" aria-label="Views">{tabs}</div></nav>'
    )
    inspector = (
        '<aside class="inspector" aria-label="Details"><header><h2>Details</h2>'
        '<button type="button" class="btn minimal" id="clear" '
        f'aria-label="Clear the selection (Esc)">{_icon("close")}Clear</button>'
        '</header><div id="inspector-body" aria-live="polite"></div></aside>'
    )
    footer = (
        f"<footer><h2>Glossary</h2>{_glossary()}"
        '<p class="small">Not affiliated with or endorsed by Salesforce, Inc. "Salesforce" and '
        '"Agentforce" are used only to describe what the tool works with.</p></footer>'
    )
    view = {"hl": page.highlights, "agents": [a.graph.name for a in agents]}
    policy = (
        f"default-src 'none'; script-src '{_hash(_JS)}'; style-src '{_hash(_CSS)}'; "
        "connect-src 'none'; base-uri 'none'; form-action 'none'"
    )
    return (
        "<!doctype html>\n"
        '<html lang="en" data-theme="dark"><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{policy}">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="referrer" content="no-referrer">'
        f"<title>Agentforce blast radius</title><style>{_CSS}</style></head>\n"
        f'<body>{nav}<div class="page"><main>{main}</main>{inspector}</div>{footer}\n'
        f"{empty}{''.join(page.templates)}\n"
        f'<script type="application/json" id="view-data">{embed_json(view)}</script>\n'
        f'<script type="application/json" id="report-data">{embed_json(report)}</script>\n'
        f"<script>{_JS}</script></body></html>\n"
    )

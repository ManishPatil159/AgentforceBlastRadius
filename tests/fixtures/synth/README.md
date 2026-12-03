# SYNTHETIC fixture

**SYNTHETIC. Not retrieved from any org, and no Salesforce template text.**

Built by `scripts/build_synth_fixture.py`; don't edit these files by hand. The agent
`Synth_Agent`, its topic and actions, and all text are made up for this project. Record IDs
follow the documented fake pattern: a real key prefix, nine zeros, a number and a valid
checksum.

- The layout is a retrieve's (D-026): metadata type folders plus `records/`.
- Action `LookUpOrder` targets `synthns__Look_Up_Order`, a managed Flow without source
  (`FlowDefinitionView` and `FlowVersionView` rows only).
- Action `CancelOrder` targets `No_Such_Flow`, which has no record at all
  (ARCHITECTURE section 6.1, "target missing").
- `agentGraph/Synth_Agent_v1_graph.json` is base64-encoded JSON, as Salesforce stores it.

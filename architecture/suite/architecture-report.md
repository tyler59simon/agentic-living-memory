# Agentic Living Memory

Open source, Apache-2.0

The ALM package installed per user, and the store it manages. One user on one computer.

## Evidence

- evidence-1: README.md
- evidence-10: core/runtime.py:35
- evidence-11: core/runtime.py:12
- evidence-12: core/cli.py:1546
- evidence-13: core/notes.py:891
- evidence-14: core/governance.py:19
- evidence-15: core/repository.py:496
- evidence-16: core/repository.py:142
- evidence-17: core/repository.py:649
- evidence-18: core/repository.py:1006
- evidence-19: core/governance.py:180
- evidence-2: hooks/claude_hooks.py:57
- evidence-20: core/search.py:1177
- evidence-21: core/sources.py:1225
- evidence-22: core/mcp_server.py:270
- evidence-23: core/background.py:17
- evidence-24: docs/ARCHITECTURE.md
- evidence-25: core/repository.py:599
- evidence-26: core/repository.py:662
- evidence-27: core/search.py:386
- evidence-28: docs/INSTALLATION.md
- evidence-29: integrations/setup.py
- evidence-3: core/runner.py:124
- evidence-30: core/cli.py:709
- evidence-31: core/runtime.py:1566
- evidence-32: core/runtime.py:349
- evidence-33: core/notes.py:603
- evidence-34: core/notes.py:1056
- evidence-35: core/governance.py:25
- evidence-36: core/governance.py:35
- evidence-37: core/governance.py:40
- evidence-38: core/repository.py:702
- evidence-39: core/folder_docs.py
- evidence-4: core/cli.py:1447
- evidence-40: core/maintenance.py:937
- evidence-41: core/maintenance.py:870
- evidence-5: core/sync.py:722
- evidence-6: core/sources.py:335
- evidence-7: docs/DOCUMENT_FOLDERS.md
- evidence-8: core/runtime.py:1120
- evidence-9: core/session_start.py:292

## Assumptions

- Five coding agents are drawn as one external system; their adapters differ only in wire format.
- The Search engine component sits in the alm command line; the hook process imports the same modules, drawn as flows to the Search indexes.

## Gaps


## Claim status

- observed: 25 elements, 0 relationships (counted per view; a flow can appear at several levels)
- not stated: 8 elements, 63 relationships (counted per view; a flow can appear at several levels)

## Layout verification

```json
{
  "ok": true,
  "diagrams": {
    "01-system-context/system-context": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 14,
      "detour_excess_max": 703,
      "label_reach_max": 324,
      "aspect_ratio": 1.005,
      "score": 43.00478989767037,
      "advisories": []
    },
    "02-containers/containers": {
      "findings": [],
      "warnings": [
        {
          "code": "readability-long-detour",
          "elements": [
            "containers-r3"
          ],
          "value": 2108
        }
      ],
      "crossings": 1,
      "bends": 40,
      "detour_excess_max": 2108,
      "label_reach_max": 364,
      "aspect_ratio": 1.167,
      "score": 221.16694659052737,
      "advisories": []
    },
    "03-components/component-alm-cli": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 24,
      "detour_excess_max": 0,
      "label_reach_max": 125,
      "aspect_ratio": 1.277,
      "score": 73.2769724424311,
      "advisories": []
    },
    "03-components/component-hook-process": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 10,
      "detour_excess_max": 0,
      "label_reach_max": 146,
      "aspect_ratio": 1.322,
      "score": 31.322033898305087,
      "advisories": []
    },
    "04-code/code-note-service": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 0,
      "detour_excess_max": 0,
      "label_reach_max": 118,
      "aspect_ratio": 2.092,
      "score": 2.0924242424242423,
      "advisories": []
    },
    "04-code/code-write-path": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 18,
      "detour_excess_max": 0,
      "label_reach_max": 118,
      "aspect_ratio": 1.1,
      "score": 55.100130890052355,
      "advisories": []
    },
    "05-overview/overview-progressive": {
      "findings": [],
      "warnings": [
        {
          "code": "readability-long-detour",
          "elements": [
            "containers-r3"
          ],
          "value": 3618
        }
      ],
      "crossings": 2,
      "bends": 54,
      "detour_excess_max": 3618,
      "label_reach_max": 714,
      "aspect_ratio": 1.284,
      "score": 363.283978517832,
      "advisories": []
    }
  }
}
```

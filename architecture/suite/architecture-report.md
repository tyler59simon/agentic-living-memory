# Agentic Living Memory

Open source, Apache-2.0

The ALM package installed per user, and the store it manages. One user on one computer.

## Evidence

- evidence-1: README.md
- evidence-10: core/runtime.py:12
- evidence-11: core/cli.py:1546
- evidence-12: core/notes.py:891
- evidence-13: core/governance.py:19
- evidence-14: core/repository.py:496
- evidence-15: core/repository.py:142
- evidence-16: core/repository.py:649
- evidence-17: core/repository.py:1006
- evidence-18: core/governance.py:180
- evidence-19: core/search.py:1177
- evidence-2: hooks/claude_hooks.py:57
- evidence-20: core/sources.py:1225
- evidence-21: core/mcp_server.py:270
- evidence-22: core/background.py:17
- evidence-23: docs/ARCHITECTURE.md
- evidence-24: core/repository.py:599
- evidence-25: core/repository.py:662
- evidence-26: core/search.py:386
- evidence-27: docs/INSTALLATION.md
- evidence-28: integrations/setup.py
- evidence-29: core/cli.py:709
- evidence-3: core/runner.py:124
- evidence-30: core/runtime.py:1566
- evidence-31: core/runtime.py:349
- evidence-32: core/notes.py:603
- evidence-33: core/notes.py:1056
- evidence-34: core/governance.py:25
- evidence-35: core/governance.py:35
- evidence-36: core/governance.py:40
- evidence-37: core/repository.py:702
- evidence-38: core/folder_docs.py
- evidence-39: core/maintenance.py:937
- evidence-4: core/sync.py:722
- evidence-40: core/maintenance.py:870
- evidence-5: core/sources.py:335
- evidence-6: docs/DOCUMENT_FOLDERS.md
- evidence-7: core/runtime.py:1120
- evidence-8: core/session_start.py:292
- evidence-9: core/runtime.py:35

## Assumptions

- Five coding agents are drawn as one external system; their adapters differ only in wire format.
- The Search engine component sits in the alm command line; the hook process imports the same modules, drawn as flows to the Search indexes.

## Gaps


## Claim status

- observed: 25 elements, 0 relationships (counted per view; a flow can appear at several levels)
- not stated: 7 elements, 60 relationships (counted per view; a flow can appear at several levels)

## Layout verification

```json
{
  "ok": true,
  "diagrams": {
    "01-system-context/system-context": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 12,
      "detour_excess_max": 504,
      "label_reach_max": 415,
      "aspect_ratio": 1.067,
      "score": 37.06689895470383,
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
          "value": 1785
        }
      ],
      "crossings": 2,
      "bends": 34,
      "detour_excess_max": 1785,
      "label_reach_max": 464,
      "aspect_ratio": 1.093,
      "score": 303.0929083665339,
      "advisories": []
    },
    "03-components/component-alm-cli": {
      "findings": [],
      "warnings": [],
      "crossings": 0,
      "bends": 20,
      "detour_excess_max": 0,
      "label_reach_max": 125,
      "aspect_ratio": 1.303,
      "score": 61.30282781328685,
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
          "value": 3668
        }
      ],
      "crossings": 2,
      "bends": 60,
      "detour_excess_max": 3668,
      "label_reach_max": 603,
      "aspect_ratio": 1.191,
      "score": 381.19113998818665,
      "advisories": []
    }
  }
}
```

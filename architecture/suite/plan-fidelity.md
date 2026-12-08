# Plan fidelity

```json
{
  "declared": {
    "elements": 32,
    "element_types": {
      "code": 7,
      "component": 10,
      "container": 8,
      "person": 1,
      "software_system": 6
    },
    "flows": 32,
    "views": 6
  },
  "compiled": {
    "elements": 32,
    "element_types": {
      "code": 7,
      "component": 10,
      "container": 8,
      "person": 1,
      "software_system": 6
    },
    "flows": 32,
    "arrows": 60,
    "views": 6
  },
  "merged": [
    "system-context-r4: flow-4, flow-5, flow-6",
    "containers-r9: flow-13, flow-14",
    "containers-r10: flow-23, flow-24",
    "containers-r12: flow-26, flow-28",
    "component-alm-cli-r6: flow-18, flow-19",
    "component-alm-cli-r7: flow-23, flow-24",
    "code-note-service-r2: flow-18, flow-19"
  ],
  "dropped": [],
  "unviewed": [],
  "views": [
    "system-context",
    "containers",
    "component-alm-cli",
    "component-hook-process",
    "code-note-service",
    "code-write-path"
  ],
  "per_view": {
    "system-context": {
      "elements": 7,
      "arrows": 8,
      "hidden_flows": 22
    },
    "containers": {
      "elements": 14,
      "arrows": 17,
      "hidden_flows": 12
    },
    "component-alm-cli": {
      "elements": 14,
      "arrows": 14,
      "hidden_flows": 3
    },
    "component-hook-process": {
      "elements": 8,
      "arrows": 8,
      "hidden_flows": 0
    },
    "code-note-service": {
      "elements": 3,
      "arrows": 2,
      "hidden_flows": 0
    },
    "code-write-path": {
      "elements": 12,
      "arrows": 11,
      "hidden_flows": 0
    }
  },
  "lossless": true,
  "augmented": true,
  "layout": {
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
  },
  "advisories": []
}
```

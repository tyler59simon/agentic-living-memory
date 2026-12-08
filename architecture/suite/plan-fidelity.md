# Plan fidelity

```json
{
  "declared": {
    "elements": 33,
    "element_types": {
      "code": 7,
      "component": 10,
      "container": 8,
      "person": 1,
      "software_system": 7
    },
    "flows": 33,
    "views": 6
  },
  "compiled": {
    "elements": 33,
    "element_types": {
      "code": 7,
      "component": 10,
      "container": 8,
      "person": 1,
      "software_system": 7
    },
    "flows": 33,
    "arrows": 63,
    "views": 6
  },
  "merged": [
    "system-context-r4: flow-4, flow-5, flow-6",
    "containers-r10: flow-14, flow-15",
    "containers-r11: flow-24, flow-25",
    "containers-r13: flow-27, flow-29",
    "component-alm-cli-r7: flow-19, flow-20",
    "component-alm-cli-r8: flow-24, flow-25",
    "code-note-service-r2: flow-19, flow-20"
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
      "elements": 8,
      "arrows": 9,
      "hidden_flows": 22
    },
    "containers": {
      "elements": 15,
      "arrows": 18,
      "hidden_flows": 12
    },
    "component-alm-cli": {
      "elements": 15,
      "arrows": 15,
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
  },
  "advisories": []
}
```

# Plan fidelity

```json
{
  "declared": {
    "elements": 60,
    "element_types": {
      "code": 17,
      "component": 22,
      "container": 9,
      "person": 1,
      "software_system": 11
    },
    "flows": 82,
    "views": 8
  },
  "compiled": {
    "elements": 60,
    "element_types": {
      "code": 17,
      "component": 22,
      "container": 9,
      "person": 1,
      "software_system": 11
    },
    "flows": 82,
    "arrows": 144,
    "views": 8
  },
  "merged": [
    "system-context-r2: flow-2, flow-4, flow-12",
    "system-context-r3: flow-8, flow-9",
    "system-context-r5: flow-11, flow-82",
    "system-context-r6: flow-19, flow-81",
    "system-context-r8: flow-67, flow-78",
    "system-context-r10: flow-70, flow-72, flow-74, flow-75",
    "containers-r5: flow-5, flow-49",
    "containers-r6: flow-6, flow-69",
    "containers-r7: flow-7, flow-58, flow-59, flow-62, flow-66",
    "containers-r16: flow-22, flow-23",
    "containers-r17: flow-24, flow-25, flow-26, flow-27, flow-28, flow-29",
    "containers-r18: flow-30, flow-31",
    "containers-r20: flow-54, flow-55",
    "containers-r25: flow-72, flow-74, flow-75",
    "containers-r26: flow-73, flow-76",
    "component-hook-process-r13: flow-24, flow-25, flow-26, flow-27, flow-28, flow-29",
    "component-alm-cli-r2: flow-5, flow-49",
    "component-alm-cli-r4: flow-7, flow-58, flow-59, flow-62",
    "component-alm-cli-r7: flow-30, flow-31",
    "component-alm-cli-r10: flow-34, flow-35",
    "component-alm-cli-r12: flow-37, flow-38",
    "component-alm-cli-r15: flow-41, flow-42, flow-45, flow-46",
    "component-alm-cli-r18: flow-54, flow-55",
    "code-note-service-r7: flow-45, flow-46",
    "code-write-path-r6: flow-41, flow-42"
  ],
  "dropped": [],
  "unviewed": [],
  "views": [
    "system-context",
    "containers",
    "component-alm-cli",
    "component-background",
    "component-hook-process",
    "code-note-service",
    "code-search-engine",
    "code-write-path"
  ],
  "per_view": {
    "system-context": {
      "elements": 12,
      "arrows": 12,
      "hidden_flows": 61
    },
    "containers": {
      "elements": 20,
      "arrows": 32,
      "hidden_flows": 33
    },
    "component-alm-cli": {
      "elements": 20,
      "arrows": 27,
      "hidden_flows": 12
    },
    "component-background": {
      "elements": 17,
      "arrows": 19,
      "hidden_flows": 0
    },
    "component-hook-process": {
      "elements": 13,
      "arrows": 13,
      "hidden_flows": 0
    },
    "code-note-service": {
      "elements": 6,
      "arrows": 8,
      "hidden_flows": 0
    },
    "code-search-engine": {
      "elements": 15,
      "arrows": 18,
      "hidden_flows": 0
    },
    "code-write-path": {
      "elements": 14,
      "arrows": 15,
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
        "bends": 20,
        "detour_excess_max": 66,
        "label_reach_max": 329,
        "aspect_ratio": 1.503,
        "name_px_on_screen": 15.4,
        "score": 61.503021148036254,
        "advisories": []
      },
      "02-containers/containers": {
        "findings": [],
        "warnings": [],
        "crossings": 11,
        "bends": 106,
        "detour_excess_max": 1038,
        "label_reach_max": 599,
        "aspect_ratio": 1.607,
        "name_px_on_screen": 11.2,
        "score": 1419.6073247160205,
        "advisories": []
      },
      "03-components/component-alm-cli": {
        "findings": [],
        "warnings": [],
        "crossings": 1,
        "bends": 56,
        "detour_excess_max": 174,
        "label_reach_max": 552,
        "aspect_ratio": 2.402,
        "name_px_on_screen": 10.2,
        "score": 270.4017571884984,
        "advisories": []
      },
      "03-components/component-background": {
        "findings": [],
        "warnings": [],
        "crossings": 0,
        "bends": 36,
        "detour_excess_max": 92,
        "label_reach_max": 166,
        "aspect_ratio": 2.599,
        "name_px_on_screen": 12.4,
        "score": 110.59850069735008,
        "advisories": []
      },
      "03-components/component-hook-process": {
        "findings": [],
        "warnings": [],
        "crossings": 0,
        "bends": 22,
        "detour_excess_max": 0,
        "label_reach_max": 135,
        "aspect_ratio": 3.205,
        "name_px_on_screen": 12.5,
        "score": 69.20505006530257,
        "advisories": []
      },
      "04-code/code-note-service": {
        "findings": [],
        "warnings": [],
        "crossings": 1,
        "bends": 16,
        "detour_excess_max": 0,
        "label_reach_max": 168,
        "aspect_ratio": 3.68,
        "name_px_on_screen": 15.5,
        "score": 151.68029739776952,
        "advisories": []
      },
      "04-code/code-search-engine": {
        "findings": [],
        "warnings": [],
        "crossings": 5,
        "bends": 32,
        "detour_excess_max": 334,
        "label_reach_max": 459,
        "aspect_ratio": 1.426,
        "name_px_on_screen": 16,
        "score": 597.4256050605061,
        "advisories": []
      },
      "04-code/code-write-path": {
        "findings": [],
        "warnings": [],
        "crossings": 1,
        "bends": 32,
        "detour_excess_max": 25,
        "label_reach_max": 139,
        "aspect_ratio": 3.8,
        "name_px_on_screen": 11.0,
        "score": 199.80045454545456,
        "advisories": []
      },
      "05-overview/overview-executive": {
        "findings": [],
        "warnings": [],
        "crossings": 3,
        "bends": 46,
        "detour_excess_max": 186,
        "label_reach_max": 196,
        "aspect_ratio": 1.031,
        "name_px_on_screen": 16,
        "score": 439.0310435931308,
        "advisories": []
      }
    }
  },
  "advisories": []
}
```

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
    "flows": 84,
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
    "flows": 84,
    "arrows": 148,
    "views": 8
  },
  "merged": [
    "system-context-r2: flow-2, flow-4, flow-12",
    "system-context-r3: flow-8, flow-9",
    "system-context-r5: flow-11, flow-84",
    "system-context-r6: flow-19, flow-83",
    "system-context-r8: flow-68, flow-79",
    "system-context-r10: flow-71, flow-73, flow-75, flow-76",
    "containers-r5: flow-5, flow-49",
    "containers-r6: flow-6, flow-70",
    "containers-r7: flow-7, flow-59, flow-60, flow-63, flow-67",
    "containers-r16: flow-22, flow-23",
    "containers-r17: flow-24, flow-25, flow-26, flow-27, flow-28, flow-29",
    "containers-r18: flow-30, flow-31",
    "containers-r21: flow-54, flow-55",
    "containers-r26: flow-73, flow-75, flow-76",
    "containers-r27: flow-74, flow-77, flow-82",
    "component-hook-process-r13: flow-24, flow-25, flow-26, flow-27, flow-28, flow-29",
    "component-alm-cli-r2: flow-5, flow-49",
    "component-alm-cli-r4: flow-7, flow-59, flow-60, flow-63",
    "component-alm-cli-r7: flow-30, flow-31",
    "component-alm-cli-r10: flow-34, flow-35",
    "component-alm-cli-r12: flow-37, flow-38",
    "component-alm-cli-r15: flow-41, flow-42, flow-45, flow-46",
    "component-alm-cli-r18: flow-54, flow-55",
    "component-alm-cli-r26: flow-74, flow-82",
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
      "hidden_flows": 63
    },
    "containers": {
      "elements": 20,
      "arrows": 33,
      "hidden_flows": 33
    },
    "component-alm-cli": {
      "elements": 21,
      "arrows": 27,
      "hidden_flows": 13
    },
    "component-background": {
      "elements": 17,
      "arrows": 20,
      "hidden_flows": 0
    },
    "component-hook-process": {
      "elements": 14,
      "arrows": 14,
      "hidden_flows": 0
    },
    "code-note-service": {
      "elements": 7,
      "arrows": 9,
      "hidden_flows": 0
    },
    "code-search-engine": {
      "elements": 14,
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
        "crossings": 15,
        "bends": 106,
        "detour_excess_max": 1308,
        "label_reach_max": 481,
        "aspect_ratio": 1.559,
        "name_px_on_screen": 11.3,
        "score": 1819.5585147002673,
        "advisories": []
      },
      "03-components/component-alm-cli": {
        "findings": [],
        "warnings": [],
        "crossings": 4,
        "bends": 58,
        "detour_excess_max": 28,
        "label_reach_max": 220,
        "aspect_ratio": 2.034,
        "name_px_on_screen": 10.3,
        "score": 576.0342870118075,
        "advisories": []
      },
      "03-components/component-background": {
        "findings": [],
        "warnings": [],
        "crossings": 1,
        "bends": 48,
        "detour_excess_max": 340,
        "label_reach_max": 188,
        "aspect_ratio": 2.528,
        "name_px_on_screen": 12.6,
        "score": 246.52789256198346,
        "advisories": []
      },
      "03-components/component-hook-process": {
        "findings": [],
        "warnings": [],
        "crossings": 0,
        "bends": 28,
        "detour_excess_max": 126,
        "label_reach_max": 105,
        "aspect_ratio": 1.125,
        "name_px_on_screen": 16,
        "score": 85.12461180124224,
        "advisories": []
      },
      "04-code/code-note-service": {
        "findings": [],
        "warnings": [],
        "crossings": 1,
        "bends": 18,
        "detour_excess_max": 439,
        "label_reach_max": 187,
        "aspect_ratio": 1.066,
        "name_px_on_screen": 16,
        "score": 155.06563126252505,
        "advisories": []
      },
      "04-code/code-search-engine": {
        "findings": [],
        "warnings": [],
        "crossings": 2,
        "bends": 38,
        "detour_excess_max": 229,
        "label_reach_max": 238,
        "aspect_ratio": 1.596,
        "name_px_on_screen": 16,
        "score": 315.5961753210497,
        "advisories": []
      },
      "04-code/code-write-path": {
        "findings": [],
        "warnings": [],
        "crossings": 1,
        "bends": 32,
        "detour_excess_max": 25,
        "label_reach_max": 139,
        "aspect_ratio": 3.931,
        "name_px_on_screen": 10.7,
        "score": 199.93136363636364,
        "advisories": []
      },
      "05-overview/overview-executive": {
        "findings": [],
        "warnings": [],
        "crossings": 3,
        "bends": 46,
        "detour_excess_max": 186,
        "label_reach_max": 196,
        "aspect_ratio": 1.048,
        "name_px_on_screen": 16,
        "score": 439.0482166446499,
        "advisories": []
      }
    }
  },
  "advisories": []
}
```

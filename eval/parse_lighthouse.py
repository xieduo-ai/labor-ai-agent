import json
import sys

def parse_lighthouse(path, label):
    d = json.load(open(path, encoding="utf-8"))
    c = d["categories"]
    a = d["audits"]
    print(f"=== {label} Lighthouse ===")
    print(f"Performance:    {round(c['performance']['score'] * 100)}")
    print(f"Accessibility:  {round(c['accessibility']['score'] * 100)}")
    print(f"Best Practices: {round(c['best-practices']['score'] * 100)}")
    print(f"SEO:            {round(c['seo']['score'] * 100)}")
    print()
    print("=== 关键指标 ===")
    for k in ["first-contentful-paint", "largest-contentful-paint",
              "cumulative-layout-shift", "total-blocking-time", "interactive"]:
        print(f"  {k}: {a[k]['displayValue']}")
    print()

if __name__ == "__main__":
    parse_lighthouse(sys.argv[1], sys.argv[2])

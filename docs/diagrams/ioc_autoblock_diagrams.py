import sys
from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path.home() / "PycharmProjects/TEC/GITHUB-noc-automation-with-fsr/content/chapter-08c-fortisase-policy"
COLORS = {
    "app":    ("#E8F5E9", "#43A047"),  # green - positive outcome / external trigger
    "soar":   ("#E3F2FD", "#1E88E5"),  # blue  - FortiSOAR
    "faig":   ("#FCE4EC", "#D81B60"),  # pink  - enforcement (FortiGate / FortiSASE)
    "out":    ("#F5F5F5", "#757575"),  # grey  - terminal / no block
}
SHAPES = {
    "box":   "rounded=1;whiteSpace=wrap;html=1;arcSize=12;",
    "start": "rounded=1;whiteSpace=wrap;html=1;arcSize=50;",
    "end":   "rounded=1;whiteSpace=wrap;html=1;arcSize=12;dashed=1;",
    "dec":   "rhombus;whiteSpace=wrap;html=1;",
    "note":  "shape=note;whiteSpace=wrap;html=1;size=12;align=left;spacingLeft=8;fillColor=#FFFDE7;strokeColor=#9E9D24;",
}
EDGE = ("edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;endArrow=block;endFill=1;fontSize=12;"
        "labelBackgroundColor=#FFFFFF;strokeColor=#424242;")
_SIDE = {"l": (0, 0.5), "r": (1, 0.5), "t": (0.5, 0), "b": (0.5, 1),
         "bl": (0.2, 1), "br": (0.8, 1)}


def label_html(header, body, hdr_px=16, body_px=13):
    lines = "<br>".join(escape(l) for l in body.split("\n")) if body else ""
    inner = (f"<font style='font-size:{hdr_px}px'><b>{escape(header)}</b></font>"
             + (f"<br><font style='font-size:{body_px}px'>{lines}</font>" if body else ""))
    return escape(inner, {'"': "&quot;"})


def diagram(name, boxes, edges, notes=()):
    cells = ['<mxCell id="0"/>', '<mxCell id="1" parent="0"/>']
    for nid, x, y, w, h, kind, colour, header, body in boxes:
        fill, stroke = COLORS[colour]
        style = SHAPES[kind] + f"fillColor={fill};strokeColor={stroke};fontSize=13;align=center;verticalAlign=middle;spacing=6;"
        if kind == "note":
            style = SHAPES["note"] + "fontSize=13;"
        cells.append(f'<mxCell id="{nid}" value="{label_html(header, body)}" style="{style}" vertex="1" parent="1">'
                     f'<mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')
    for i, (src, dst, label, exit_s, entry_s) in enumerate(edges):
        a, b = _SIDE[exit_s], _SIDE[entry_s]
        style = (EDGE + f"exitX={a[0]};exitY={a[1]};exitDx=0;exitDy=0;"
                 f"entryX={b[0]};entryY={b[1]};entryDx=0;entryDy=0;")
        cells.append(f'<mxCell id="e{i}" value="{escape(label, {chr(34): "&quot;"})}" style="{style}" edge="1" '
                     f'parent="1" source="{src}" target="{dst}"><mxGeometry relative="1" as="geometry"/></mxCell>')
    return (f'<diagram name="{escape(name)}" id="{name.lower()}"><mxGraphModel grid="0" page="0">'
            f'<root>{"".join(cells)}</root></mxGraphModel></diagram>')


flow = diagram("IOC Auto-Block flow", [
    ("trig", 300, 0, 300, 60, "start", "caller" if False else "app", "FortiGate IPS alert", "Creates an alert in FortiSOAR"),
    ("pb", 270, 90, 360, 60, "box", "soar", "Reputation, Block, Approve playbook", "Runs on every new IPS alert"),
    ("look", 270, 180, 360, 60, "box", "soar", "FortiGuard + VirusTotal", "IP reputation lookups; alert and indicator enriched"),
    ("dec", 310, 270, 280, 120, "dec", "soar", "Critical?", "FortiGuard risk 80+ or\nVirusTotal 10+ malicious"),
    ("nc", 20, 300, 220, 60, "end", "out", "Not critical", "Comment on the alert only"),
    ("dup", 660, 280, 220, 84, "note", "out", "Duplicate alerts", "Never shorten an approved block"),
    ("feed", 300, 440, 300, 80, "box", "soar", "SOAR Auto-Block feed record", "Valid 2 hours. Single source of truth for both paths."),
    ("pa", 20, 590, 300, 90, "box", "faig", "FortiGate", "Pulls the feed every 1 min (TAXII). Deny policy on inbound and outbound traffic."),
    ("pbk", 580, 590, 300, 90, "box", "faig", "FortiSASE", "Sync playbook mirrors the feed into the block group on a deny outbound policy. Also runs every 5 min."),
    ("mail", 340, 590, 220, 90, "box", "soar", "SOC admins emailed", "Approve / Deny link, no login needed"),
    ("ans", 360, 720, 180, 50, "box", "soar", "SOC admin decides", ""),
    ("appr", 60, 800, 280, 70, "box", "app", "Approve", "Record valid 30 days"),
    ("deny", 560, 800, 280, 70, "box", "out", "Deny (or Unblock IOC)", "Record expires now; sync removes the host"),
    ("foot", 20, 900, 860, 50, "note", "out", "No answer within 2 hours", "The record lapses on its own and both paths drop the block."),
], [
    ("trig", "pb", "", "b", "t"),
    ("pb", "look", "", "b", "t"),
    ("look", "dec", "", "b", "t"),
    ("dec", "nc", "Not critical", "l", "r"),
    ("dec", "feed", "Critical", "b", "t"),
    ("feed", "pa", "", "l", "t"),
    ("feed", "pbk", "", "r", "t"),
    ("feed", "mail", "", "b", "t"),
    ("mail", "ans", "", "b", "t"),
    ("ans", "appr", "Approve", "l", "t"),
    ("ans", "deny", "Deny", "r", "t"),
])

life = diagram("IOC Auto-Block lifecycle", [
    ("crit", 20, 200, 190, 70, "start", "soar", "Critical verdict", "IP scored critical"),
    ("pend", 280, 180, 240, 110, "box", "soar", "Blocked 2 hours", "Pending SOC approval. Blocked on FortiGate and FortiSASE."),
    ("appr", 630, 180, 250, 110, "box", "app", "Blocked 30 days", "SOC admin approved. Duplicate alerts never shorten it. Lapses after 30 days, or on Unblock."),
    ("rem", 260, 370, 320, 130, "end", "out", "Removed", "FortiGate: drops it at the next feed pull (within 1 min).\nFortiSASE: drops it at the next sync (within 5 min, or at once on Deny / Unblock)."),
], [
    ("crit", "pend", "Critical", "r", "l"),
    ("pend", "appr", "Approve", "r", "l"),
    ("pend", "rem", "Deny / Unblock, or no answer in 2 h", "b", "t"),
    ("appr", "rem", "", "b", "r"),
])

if __name__ == "__main__":
    scratch = Path(__file__).parent
    for stem, body in (("ioc-autoblock-flow", flow), ("ioc-autoblock-lifecycle", life)):
        p = OUT / f"{stem}.drawio"
        p.write_text(f'<mxfile host="drawio-diagrams">{body}</mxfile>\n')
        print("wrote", p)
    sys.path.insert(0, str(scratch))
    from check_drawio import main as _check
    for stem in ("ioc-autoblock-flow", "ioc-autoblock-lifecycle"):
        rc = _check(["check_drawio.py", str(OUT / f"{stem}.drawio")])
        print(stem, "validator rc", rc)

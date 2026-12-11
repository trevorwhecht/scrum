"""Job 2371: at 430 px the job viewer's Screens section shows, its images load, and the viewer has no sideways scroll."""
import json, os, struct, unittest, zlib

import browser_env
import test_dashboard_mobile_390_browser as base

JOB = "007-human"

SCRIPT = r"""
let chromium;
try { ({chromium} = require("playwright")); } catch (e) { console.log(JSON.stringify({skip: "playwright module not found"})); process.exit(0); }
(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({skip: "chromium failed to launch: " + String(e.message).split("\n")[0]})); return; }
  try {
    const page = await browser.newPage({viewport: {width: +process.env.WIDTH, height: 844}});
    page.setDefaultTimeout(120000);
    await page.goto(process.env.DASH_URL);
    await page.waitForSelector(".card[data-key]");
    await page.click(".card[data-key]");
    await page.waitForSelector("#screens img");
    await page.waitForFunction(() => [...document.querySelectorAll("#screens img")].every(i => i.complete));
    const out = await page.evaluate(() => {
      const v = document.getElementById("viewer"), imgs = [...document.querySelectorAll("#screens img")];
      return {rows: document.querySelectorAll("#screens h4").length, heading: document.querySelector("#screens h3").textContent,
        natural: imgs.map(i => i.naturalWidth), widths: imgs.map(i => Math.round(i.getBoundingClientRect().width)),
        tops: imgs.map(i => Math.round(i.getBoundingClientRect().top)), scroll: v.scrollWidth, client: v.clientWidth,
        lazy: imgs.every(i => i.loading === "lazy"), targets: [...document.querySelectorAll("#screens a")].map(a => a.target),
        docScroll: document.documentElement.scrollWidth, innerWidth};
    });
    console.log(JSON.stringify(out));
  } finally { await browser.close(); }
})().catch(e => { console.log(JSON.stringify({error: String(e.stack)})); });
"""


def png(w, h):
    """A valid solid-grey w x h PNG, built with zlib."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + b"\x80" * w for _ in range(h))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class RenderShotsBrowser(unittest.TestCase):
    setUp = base.DashboardMobile390BrowserTest.setUp

    def test_screens_fit_430px(self):
        d = self.tmp_job = next(self.board_path.parent.glob(f"jobs/{JOB}")) / "round-1" / "render"
        d.mkdir(parents=True)
        (d / "home-430.png").write_bytes(png(430, 600))
        (d / "home-1920.png").write_bytes(png(1920, 1080))
        (d / "manifest.json").write_text(json.dumps({"pages": [{"path": "/", "shots": ["home-430.png", "home-1920.png"]}]}))
        env = dict(os.environ, WIDTH="430", DASH_URL=f"http://127.0.0.1:{self.server.server_address[1]}/dashboard.html")
        got = browser_env.run(self, self.node, SCRIPT, env)
        self.assertNotIn("error", got, got)
        self.assertEqual((got["heading"], got["rows"]), ("Screens", 1), got)
        self.assertTrue(all(n > 0 for n in got["natural"]) and len(got["natural"]) == 2, got)
        self.assertTrue(got["lazy"], got)
        self.assertEqual(got["targets"], ["_blank", "_blank"], got)
        self.assertLessEqual(got["scroll"], got["client"], got)
        self.assertLessEqual(got["docScroll"], 430, got)
        self.assertLessEqual(max(got["widths"]), got["client"], got)
        self.assertLess(got["tops"][0], got["tops"][1], "stacked, phone shot first")


if __name__ == "__main__":
    unittest.main()

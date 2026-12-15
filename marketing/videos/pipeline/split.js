// Joins two panes' frames into one frame of the video's size (pipeline/split.py): the name bars on top, each
// pane's page under its bar, a divider over the seam. compose(left, right, names, layout) takes the two frames as
// base64 JPEG and gives the joined one as base64 JPEG.
window.__split = {
  async compose(left, right, names, o) {
    const load = async (b64) => {
      const img = new Image();  // onload, not decode(): a page run under a virtual clock never finishes a decode
      await new Promise((ok, no) => {
        img.onload = ok;
        img.onerror = () => no(new Error("a pane's frame is not an image"));
        img.src = "data:image/jpeg;base64," + b64;
      });
      return img;
    };
    const [a, b] = await Promise.all([load(left), load(right)]);
    const c = document.createElement("canvas");
    c.width = o.w; c.height = o.h;
    const g = c.getContext("2d");
    g.fillStyle = "#0f1b2d";
    g.fillRect(0, 0, o.w, o.h);
    g.drawImage(a, 0, o.label);
    g.drawImage(b, o.pane, o.label);
    g.fillStyle = "#f8fafc";
    g.font = `600 ${Math.round(o.label * 0.56)}px "Ubuntu Sans","Ubuntu","DejaVu Sans",sans-serif`;
    g.textBaseline = "middle";
    g.textAlign = "center";
    names.forEach((name, i) => g.fillText(name, o.pane * i + o.pane / 2, o.label / 2 + 1));
    g.fillStyle = "#64748b";
    g.fillRect(o.pane - o.divider / 2, 0, o.divider, o.h);
    const url = c.toDataURL("image/jpeg", 0.92);
    return url.slice(url.indexOf(",") + 1);
  },
};

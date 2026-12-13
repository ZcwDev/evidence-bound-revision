"""Measure ink near hand-traced paths. For dark, filled arrowheads on light backgrounds.
This is a reading aid. It never edits the image, infers labels, or certifies an edge.
"""
import argparse, json, math
from hashlib import sha256
from pathlib import Path
from statistics import median


def need(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "Duplicate field")
    return d


def digest(path):
    with path.open("rb") as file:
        h = sha256()
        for block in iter(lambda: file.read(65536), b""):
            h.update(block)
        return h.hexdigest()


def ink_test(image, threshold):
    w, h = image.size
    need(image.mode in ("RGB", "RGBA", "L", "LA"), "Use a direct RGB or grayscale raster")
    pixels = image.load()
    def ink(x, y):
        i, j = round(x), round(y)
        if not (0 <= i < w and 0 <= j < h):
            return False
        pixel = pixels[i, j]
        if type(pixel) is int:
            return pixel < threshold
        if len(pixel) == 2:
            light, alpha = pixel
        else:
            light = 0.299 * pixel[0] + 0.587 * pixel[1] + 0.114 * pixel[2]
            alpha = pixel[3] if len(pixel) == 4 else 255
        return (255 - light) * alpha > (255 - threshold) * 255
    return ink


def axis(a, b):
    x, y = a
    length = math.dist(a, b)
    need(length >= 4, "Supply separate bend points")
    dx, dy = (b[0] - x) / length, (b[1] - y) / length
    return length, lambda t, k: (x + dx*t - dy*k, y + dy*t + dx*k)


def band(ink, sample, t, radius=3):
    # Nearest connected dark run on a perpendicular transect.
    start = next((s for j in range(radius + 1) for s in ((0,) if not j else (j,-j))
                  if ink(*sample(t, s))), None)
    if start is None:
        return 0, 0
    l = u = start
    while l > -36 and ink(*sample(t, l - 1)):
        l -= 1
    while u < 36 and ink(*sample(t, u + 1)):
        u += 1
    return u - l + 1, (u + l)*0.5


def terminal(ink, p, q, direct):
    length, pos = axis(p,q)
    limit = min(106, int(length * (0.46 if direct else 0.84)))
    out = dict(point=[round(v,1) for v in p], observation="uncertain")
    if limit < 21:
        return dict(out, reason="short terminal segment")
    widths, centers = zip(*(band(ink,pos,t) for t in range(1,limit+1)))
    body = widths[round(limit * 0.63):]
    shaft = median(body)
    out.update(shaft_px=shaft, examined_px=limit)
    if not (1.5 <= shaft <= 9 and limit >= 10 * shaft):
        return dict(out, reason="scale or line width")
    first = max(3,round(shaft*1.55))
    last = min(limit-3,round(shaft*10))
    guide = median(centers[round(limit*0.63):])
    wide, run, longest, starts = [], 0, 0, []
    for k in range(first-1,last):
        w = widths[k]
        centered = abs(centers[k]-guide) <= max(2.2, w*0.26)
        if w > max(4,2.15*shaft) and w <= 9*shaft and centered:
            run += 1
            wide.append(k+1)
        else:
            run = 0
        if run > longest:
            longest = run
            starts = [k+2-run,k+1]
    out.update(broad_band_px=longest, interval_px=starts)
    if sum(x==0 for x in widths) > limit * 0.12:
        return dict(out,reason="weak path")
    if longest >= max(3,round(shaft*1.35)):
        low, high = starts
        apex = widths[max(1,low-max(3,round(shaft*2))):low-1]
        flare = widths[low-1:high]
        tail = widths[high:min(limit,high+max(4,round(shaft*3)))]
        out.update(peak_width_px=max(flare))
        if (apex and min(apex)<max(flare)*0.70 and tail and min(tail)<=1.6*shaft
                and max(flare)>=3*shaft and high <= 9*shaft):
            return dict(out,observation="flare")
        return dict(out,reason="broad mark without a clear taper")
    # At a shallow angle the first few samples can graze the box outline.
    # Discount a single narrow spike here only if a continuous shaft follows.
    clear = max(first, round(shaft * 4))
    border = (longest <= 1 and max(wide,default=0) < clear
              and max(widths[first-1:clear]) < 3.0*shaft)
    if (not wide or border) and sum(0 < w <= 1.9*shaft for w in widths[clear-1:last]) >= (last-clear+1)*0.91:
        return dict(out,observation="shaft")
    return dict(out,reason="mixed widths")


def branches(ink, points):
    """Test for lines continuing past apparent corners. Never infer a junction at a crossing."""
    alerts = []
    for i in range(1, len(points)-1):
        left, p, right = points[i-1:i+2]
        d, one = axis(p, left)
        f, two = axis(p, right)
        # Straight traversals at a crossover need no bend annotation.
        turn = sum((p[k]-left[k])*(right[k]-p[k]) for k in range(2))/(d*f)
        if turn > 0.975:
            continue
        reach = min(32,int(min(d,f)*0.66))
        if reach < 15:
            alerts.append(dict(index=i, reason="short adjacent segment"))
            continue
        # Extend each incoming arm beyond the apparent bend. A continuing
        # opposite arm makes the choice of the next segment ambiguous.
        hits=[]
        for direction in (one,two):
            samples = [any(ink(*direction(-t,z)) for z in (0,-1,1,-2,2,-3,3))
                       for t in range(max(7, reach//3),reach+1)]
            hits.append(round(sum(samples)/len(samples),3))
        if max(hits) >= 0.62 or turn < -0.96:
            alerts.append(dict(index=i, reason="possible continuation past bend", fractions=hits))
    return alerts


def probe(ink, points):
    total, gaps, streak, largest = 0, 0, 0, 0
    for a,b in zip(points, points[1:]):
        dist, sample = axis(a,b)
        for t in range(0,int(dist)+1,2):
            total += 1
            if any(ink(*sample(t, i)) for i in (0,-1,1,-2,2,-3,3)):
                streak = 0
            else:
                gaps += 1
                streak += 1
                largest = max(largest,streak)
    a = terminal(ink,points[0],points[1],len(points)==2)
    b = terminal(ink,points[-1],points[-2],len(points)==2)
    tips = ("shaft","flare")
    hint = "inspect"
    junctions = branches(ink,points)
    if not junctions and gaps/total <= 0.05 and largest <= 3:
        ends = a["observation"], b["observation"]
        if ends == tips:
            hint = "end"
        elif ends == tips[::-1]:
            hint = "start"
    return dict(start=a,end=b,ink_samples=total-gaps,samples=total,
                longest_gap_samples=largest,ambiguous_vertices=junctions,possible_tip=hint)


def inspect(image_path, plan):
    from PIL import Image
    need(type(plan) is dict and set(plan) <= {"width","height","threshold","traces"}, "Unexpected fields")
    need(image_path.is_file() and not image_path.is_symlink() and image_path.stat().st_size<=48000000,"Use a local regular image")
    hashed = digest(image_path)
    t = plan.get("threshold",150)
    need(type(t) is int and 25<=t<=225,"Check threshold")
    items = plan["traces"]
    need(type(items) is dict and 0<len(items)<=60,"Supply a named trace per line")
    with Image.open(image_path) as im:
        w,h = im.size
        need((w,h)==(plan["width"],plan["height"]) and w*h<=22000000 and getattr(im,"n_frames",1)==1, "Recheck pixel dimensions and frame")
        need(im.getexif().get(274,1)==1,"Check image rotation first")
        ink = ink_test(im,t)
        results={}
        for name,z in items.items():
            need(type(name) is str and name.strip() and len(name)<=90,"Use short trace names")
            need(type(z) is list and 2<=len(z)<=18,"Specify both ends and all bends")
            for q in z:
                need(type(q) is list and len(q)==2 and all(type(a) in (float,int) and math.isfinite(a) for a in q)
                     and 0<=q[0]<w and 0<=q[1]<h,"Recheck trace positions")
            need(sum(math.dist(a,b) for a,b in zip(z,z[1:]))<=16000,"Trace exceeds length limit")
            results[name]=probe(ink,z)
    need(digest(image_path)==hashed,"Changed image")
    return dict(sha256=hashed,width=w,height=h,threshold=t,traces=results,
                interpretation="Width screen only. Verify each possible tip, stroke, endpoint, label and crossing on the actual figure.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image",type=Path)
    parser.add_argument("traces",type=Path)
    p=parser.parse_args()
    spec=json.loads(p.traces.read_text(encoding="utf-8-sig"),object_pairs_hook=unique)
    print(json.dumps(inspect(p.image,spec),ensure_ascii=False,allow_nan=False,indent=2))


if __name__=="__main__":
    main()

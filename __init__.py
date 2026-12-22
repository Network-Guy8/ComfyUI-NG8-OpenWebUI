"""NG8 Open WebUI prompt node."""
import asyncio
import base64
import io
import json
import os
import re
import time
from urllib import request, error, parse

import numpy as np
from PIL import Image

WEB_DIRECTORY = "./web"
DEFAULT = os.getenv("OPENWEBUI_URL", "").strip()
KEY = os.getenv("OPENWEBUI_API_KEY", "").strip()
EXTRA = os.getenv("OPENWEBUI_ALLOWED_URLS", "").split(",")


def clean(url):
    url = url.strip().rstrip("/")
    if not url or any(ord(c) < 33 or ord(c) > 126 or c in "\\?#@" for c in url):
        return ""
    try:
        p = parse.urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.port == 0:
            return ""
    except ValueError:
        return ""
    return url


def endpoint(override):
    if not KEY or not clean(DEFAULT):
        raise ValueError("Configure OPENWEBUI_URL (HTTPS) and OPENWEBUI_API_KEY before starting ComfyUI.")
    base = clean(override if override.strip() else DEFAULT)
    if not base or base not in {clean(x) for x in [DEFAULT] + EXTRA}:
        raise ValueError("Untrusted override. Add the exact HTTPS base URL to OPENWEBUI_ALLOWED_URLS at startup.")
    return base


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def api(base, path, payload=None, timeout=15):
    body = None if payload is None else json.dumps(payload).encode()
    try:
        req = request.Request(base + path, body, headers={
            "Authorization": "Bearer " + KEY, "Content-Type": "application/json"})
        opener = request.build_opener(request.ProxyHandler({}), NoRedirect())
        with opener.open(req, timeout=timeout) as response:
            return json.load(response)
    except error.HTTPError as exc:
        exc.close()
        msg = f"Open WebUI HTTP {exc.code}. Check API permissions, model and endpoint."
    except Exception:
        msg = "Open WebUI connection or response failed. Check TLS, connectivity and timeout."
    raise RuntimeError(msg)


def catalog(override):
    base = endpoint(override)
    def ids(path):
        data = api(base, path)
        if isinstance(data, dict):
            data = data.get("data", data.get("items"))
        if not isinstance(data, list):
            raise ValueError("Unexpected catalog response.")
        return sorted({x["id"] for x in data if isinstance(x, dict)
                       and isinstance(x.get("id"), str) and x.get("is_active", True)
                       and KEY not in x["id"] and base not in x["id"]})
    return {"models": ids("/api/models"), "skills": ids("/api/v1/skills/")}


def picture(tensor):
    rgb = tensor.detach().cpu().float().numpy()
    image = Image.fromarray(np.clip(rgb * 255 + 0.5, 0, 255).astype(np.uint8))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    data = base64.b64encode(buf.getvalue()).decode("ascii")
    return {"type": "image_url", "image_url": {"url": "data:image/png;base64," + data}}


_SEC = r"(\d{1,5}(?:\.\d+)?)\s*-?\s*(?:s|secs?|seconds?)\b"

_TOTAL = re.compile(
    r"\b(?:total\s+)?(?:duration|(?:video|clip|animation)\s+length|runtime)"
    r"\s*(?:is|of|[:=])?\s*" + _SEC +
    r"|\b(?:video|clip|animation)\s+(?:lasts?|runs?|is)\s+(?:for\s+)?" + _SEC +
    r"|(?<![\w.])" + _SEC + r"\s+(?:video|clip|animation)\b"
    r"|(?:^|[!?;\n]|\.(?!\d))\s*" + _SEC + r"(?=\s*(?:[.!?;]|$))",
    re.I | re.M
)

_RANGE = re.compile(
    r"(?<![\w.])(\d{1,5}(?:\.\d+)?)\s*s?\s*[-\u2013\u2014]\s*" + _SEC,
    re.I
)


def resolve_duration(prompt, manual):
    """Resolve duration in seconds from explicit text or a timeline."""
    totals = {
        float(next(g for g in match.groups() if g))
        for match in _TOTAL.finditer(prompt)
    }

    source = "prompt"

    if not totals:
        end = 0.0

        for start, stop in _RANGE.findall(prompt):
            if float(start) != end or float(stop) <= end:
                break
            end = float(stop)
        else:
            if end:
                totals.add(end)
                source = "timeline"

    if len(totals) == 1:
        value = totals.pop()

        if value > 0:
            return float(value), source

    if manual is not None:
        return float(manual), "manual"

    return 4.0, "default"



def split_h3_prompt(text):
    """Separate persistent H3 conditioning from temporal actions."""

    clock = r"\d+(?:\.\d+)?\s*s"

    cue = re.compile(
        rf"^(?:{clock}\s*:|\[\s*{clock}\s*[-\u2013\u2014]\s*{clock}\s*\]\s*:?)",
        re.I
    )

    header = re.compile(
        r"^(?:integrated_multimodal_description|overall_soundscape|"
        r"non[-_]diegetic_music|sound_effects|audio|visual identity)\s*:",
        re.I
    )

    scene = []
    schedule = []
    active = False

    for raw in text.splitlines():
        line = raw.strip()

        if line.startswith(chr(96) * 3):
            continue

        clean = re.sub(
            r"^[-*\u2022]\s+", "", line
        ).replace("**", "").strip()

        if re.fullmatch(r"Timeline\s*:", clean, re.I):
            active = False
            continue

        if re.fullmatch(
            r"(?:Total\s+)?Duration\s*:\s*"
            r"\d+(?:\.\d+)?\s*(?:s|seconds?)\.?",
            clean,
            re.I
        ):
            continue

        match = cue.match(clean)

        if match:
            label = re.sub(r"\s+", "", match.group())
            label = label.replace("\u2013", "-")
            label = label.replace("\u2014", "-").lower()

            if label.startswith("["):
                label = label.rstrip(":")

            action = clean[match.end():].strip()

            schedule.append(
                (label + " " + action).rstrip()
            )

            active = True

        elif header.match(clean):
            active = False

            clean = re.sub(
                r"^non-diegetic_music",
                "non_diegetic_music",
                clean,
                flags=re.I
            )

            scene.append(clean)

        elif active and line:
            schedule[-1] += " " + line

        elif not active:
            scene.append(raw)

    if not schedule:
        return text, ""

    global_prompt = "\n".join(scene).strip()
    prompt_schedule = "\n".join(schedule).strip()

    return global_prompt, prompt_schedule



def _ng8_heights(text,count):
    import re
    import unicodedata
    block=re.compile(r"(?is)\[References\](.*?)\[/References\]")
    chunks=block.findall(text)
    clean=block.sub("",text).strip()
    if re.search(r"(?i)\[/?References\]",clean):
        raise ValueError("NG8 incomplete reference block. Retry without cache.")
    if not chunks:
        print("[NG8] No reference block. Keeping prompt.")
        return text,{}
    if not clean: raise ValueError("NG8 received references without a video prompt.")
    num=r"(?:\d{1,5}(?:[.,]\d{1,4})?)"
    unit=r"(?:mm|cm|m|meters?|metres?|centimeters?|centimetres?|inches|inch|in|ft|feet|foot|['\"])"
    one=num+r"\s*"+unit
    size=re.compile(r"(?:approx(?:imately)?\.?\s*|[~\u2248]\s*)?"+one+
        r"(?:\s*"+num+r"\s*(?:inches|inch|in|\"))?(?:\s*(?:\(\s*"+one+r"\s*\)|/\s*"+one+r"))?(?:\s+tall)?(?:\s*\(approx\.?\))?\.?",re.I)
    idx=re.compile(r"^(?:[\[<]?\s*(?:picture|image|ref(?:erence)?)\s*#?\s*(\d{1,3})\s*[\]>]?|(\d{1,3})(?=\s*\|))(?=\s|[|:=-]|$)",re.I)
    seen={}
    def skip(row):
        print("[NG8] Skipped reference row:",ascii(row[:160]))
    for chunk in chunks:
        for rawrow in chunk.splitlines():
            row=unicodedata.normalize("NFKC",rawrow)
            row=re.sub(r"[\u2018\u2019\u2032]","'",row)
            row=re.sub(r'[\u201c\u201d\u2033]','"',row)
            row=re.sub(r"[\u2013\u2014]","-",row)
            row=re.sub(r"[*\x60\\]","",row).strip(" \t|")
            row=re.sub(r"^(?:[-+\u2022]|\d+[.)])\s+","",row)
            if not row or re.fullmatch(r"[-: |]+",row): continue
            m=idx.match(row)
            if not m:
                skip(rawrow)
                continue
            n=int(m[1] or m[2])
            body=row[m.end():].strip(" \t|:=-")
            if not 1<=n<=count or re.search(r"(?i)\b(?:picture|image)\s*#?\s*\d",body):
                skip(rawrow)
                continue
            parts=re.split(r"\s*(?:\||:|=)\s*|\s+-\s+|,\s+",body)
            value=parts[-1].strip()
            if re.match(r"(?i)^(?:weight|width|length|age)\b",parts[-2].strip() if len(parts)>1 else ""):
                skip(rawrow)
                continue
            value=re.sub(r"(?i)^(?:(?:physical|standing)\s+)?(?:height|size reference)\s+","",value)
            if value.lower() in {"n/a","unknown","none","not specified"}: continue
            if not size.fullmatch(value) or float(re.search(num,value)[0].replace(",","."))<=0:
                skip(rawrow)
                continue
            seen.setdefault(n,set()).add(value)
    result={}
    for n in range(1,count+1):
        vals=seen.get(n,set())
        if len(vals)==1: result[n]=next(iter(vals))
        msg="conflicting heights, omitted" if len(vals)>1 else "no readable height"
        print(f"[NG8] Picture {n} height: {result.get(n,msg)}")
    return clean,result


def _ng8_height_block(scene,schedule,values,original):
    import re
    aliases={int(i):name for i,name in re.findall(r"(?im)^[ \t]*Image[ \t]+(\d+)[ \t]+is[ \t]+([\w-]+)[ \t]*\.?[ \t]*$",original)}
    rows=[]
    for n,v in sorted(values.items()):
        tag=f"<Picture {n}>"
        if tag not in schedule: continue
        name=aliases.get(n,"")
        rows.append(f"{tag} | {name} | {v}")
    if not rows: return scene
    return scene.rstrip()+"\n\n[References]\n"+"\n".join(rows)+"\n[/References]"


def _ng8_group_shots(schedule, labels, original):
    import re
    labels=list(labels)
    # Keep the existing parser for all other input formats.
    try:
        baseline=_ng8_original_groups("",labels,original).splitlines()
    except ValueError:
        return _ng8_original_groups(schedule,labels,original)
    refs=re.findall(r"(?im)^\s*Image\s+(\d+)\s+is\s+([\w-]+)\s*\.?\s*$",original)
    try:
        enhanced=_ng8_original_groups(schedule,labels,"").splitlines()
    except ValueError:
        print("[NG8] Unusable shot numbering. Keeping original actions.")
        return "\n".join(baseline)

    def name_pattern(name):
        return r"(?<!\w)"+re.escape(name)+r"(?!\w)"

    def check(body,source):
        tags=re.findall(r"<Picture\s+(\d+)>",body,re.I)
        expected={n for n,name in refs if re.search(name_pattern(name),source,re.I)}
        if re.search(r"<\s*pic",re.sub(r"<Picture\s+\d+>","",body,flags=re.I),re.I):
            return "malformed picture reference"
        if set(tags)-expected or re.search(r"\[Shot|overall_soundscape:|non_diegetic_music:",body,re.I):
            return "unexpected reference or field"
        for number,name in refs:
            pat=name_pattern(name)
            if bool(re.search(pat,body,re.I)) != (number in expected):
                return "cast mismatch"
            if any(n!=number for n in re.findall(pat+r"\s*<Picture\s+(\d+)>",body,re.I)):
                return "swapped reference"
        if len(expected)==1 and re.search(r"\balone\b",source,re.I) and not re.search(r"\b(alone|solo|only|sole)\b",body,re.I):
            return "solo instruction lost"
        for pattern in (r"\bwav(?:e[sd]?|ing)\b",r"\bhigh[- ]?five\b",r"\bsmil(?:e[sd]?|ing)\b",r"\b(?:crouch\w*|squat\w*|kneel\w*)\b",r"\bright\b",r"\bleft\b"):
            if re.search(pattern,source,re.I) and not re.search(pattern,body,re.I):
                return "action or direction missing"
        return ""

    output=[]
    for i,(label,base,new) in enumerate(zip(labels,baseline,enhanced),1):
        prefix=f"{label} [Shot {i}] "
        body=new[len(prefix):]
        reason=check(body,base[len(prefix):])
        if reason:
            print(f"[NG8] Shot {i}: original action ({reason})")
            output.append(base)
            continue
        body=re.sub(r"\s*<Picture\s+\d+>","",body,flags=re.I)
        for number,name in refs:
            body=re.sub(name_pattern(name),lambda m:name,body,flags=re.I)
            body=re.sub(name_pattern(name),lambda m:name+" <Picture "+number+">",body,count=1)
        print(f"[NG8] Shot {i}: enhanced action retained")
        output.append(prefix+body.strip())
    return "\n".join(output)


def _ng8_original_groups(schedule, labels, original):
    import re
    labels=list(labels)
    groups=[]
    # Explicit prose paragraphs are authoritative when they cover all three shots.
    parts=re.findall(r"(?im)^\s*(first|next|finally)\s*[:,]\s*([^\n]+)",original)
    refs=re.findall(r"(?im)^\s*Image\s+(\d+)\s+is\s+([\w-]+)\s*\.?\s*$",original)
    if len(labels)==3 and [p.lower() for p,_ in parts]==["first","next","finally"] and len(refs)==2:
        names=[name for _,name in refs]
        if len(set(names))==2 and all(re.search(r"\b"+re.escape(names[i])+r"\b",parts[i][1],re.I) for i in range(2)) and re.match(r"both\b",parts[2][1],re.I):
            groups=[a.strip() for _,a in parts]
            groups[2]=re.sub(r"^both\b"," and ".join(names),groups[2],flags=re.I)
            for i,line in enumerate(groups):
                for number,name in refs:
                    line=re.sub(r"\b"+re.escape(name)+r"\b(?!\s*<Picture)",name+" <Picture "+number+">",line,count=1,flags=re.I)
                groups[i]=line

    if not groups:
        for row in schedule.splitlines():
            body=re.sub(r"^\s*(?:\d+(?:\.\d+)?s\s*:|\[[^]]+s\]\s*:?)\s*","",row,flags=re.I)
            m=re.match(r"\[Shot(?:ly)?\s+(\d+)\]\s*",body,re.I)
            if m:
                k=int(m[1])
                if k==len(groups)+1: groups.append("")
                elif k!=len(groups) or k==0: raise ValueError("NG8: out-of-order shot labels")
                body=body[m.end():]
            if not groups: raise ValueError("NG8: expected [Shot 1] after the first timestamp")
            groups[-1]=(groups[-1]+" "+body).strip()
    if len(groups)!=len(labels) or not all(groups):
        raise ValueError(f"NG8: got {len(groups)} shot groups for {len(labels)} windows. Check numbered shot labels.")
    return "\n".join(f"{t} [Shot {i}] {a}" for i,(t,a) in enumerate(zip(labels,groups),1))


def _ng8_merge_cues(original, enhanced):

    def rows(text):

        result = {}

        for line in text.splitlines():

            label, _, action = line.partition(" ")

            key = tuple(
                re.findall(
                    r"\d+(?:\.\d+)?",
                    label
                )
            )

            key = tuple(float(x) for x in key)

            if not key or key in result or not action.strip():
                return {}

            result[key] = (
                label,
                action.strip()
            )

        return result

    src = rows(original)
    gen = rows(enhanced)

    # Reject missing, duplicate or changed timestamps

    if not src or src.keys() != gen.keys():

        print(
            "[NG8] Cue mismatch. "
            "Using original schedule."
        )

        return original

    out = []

    for key, (label, old) in src.items():

        new = gen[key][1]

        # NG8 manual cue guard: the user owns the shot and picture tags.
        shot = r"\[Shot\s+\d+\]"
        pic = r"<Picture\s+[1-8]>"
        # Discard auto-added shot prefixes on unnumbered user actions.
        if not re.search(shot, old, re.I):
            new = re.sub(r"^(?:\[Shot\s+\d+\]\s*)+", "", new, flags=re.I).strip()
        clean = re.sub(pic, "", new, flags=re.I)
        if (not new or re.search(r"[<>]|\[\s*shot", re.sub(shot, "", clean, flags=re.I), re.I)
                or re.findall(shot, old, re.I) != re.findall(shot, new, re.I)
                or bool(re.match(shot, old, re.I)) != bool(re.match(shot, new, re.I))
                or re.findall(pic, old, re.I) != re.findall(pic, new, re.I)):
            new = old
            print("[NG8] Restored original cue after tag mismatch:", label)

        # Original timing, enhanced description

        out.append(label + " " + new)

    print(
        "[NG8] Enhanced actions with original timing"
    )

    return "\n".join(out)



def _ng8_clean_tags(text):
    import re
    return re.sub(r"<[ \t]*picture[ \t]*(?:(?:and\b|#)[ \t]*)?([1-8])[ \t]*>",
                  r"<Picture \1>", text, flags=re.I)


def _ng8_restore_audio(text, user):
    import re
    # Accept standalone global instructions, not individual timed cues.
    requests=[]
    for line in user.splitlines():
        if re.match(r"^\s*(?:\d+(?:\.\d+)?\s*s\s*:|\[|(?:first|next|then|finally|shot)\b)",line,re.I):
            continue
        line=re.sub(r"^\s*(?:overall_soundscape|audio)\s*:\s*", "",line,flags=re.I)
        requests.extend(re.split(r"[.!?;]\s*|,\s*(?=no\b)",line.lower()))
    mute=music=voices=quiet=False
    for part in requests:
        part=part.strip()
        if part in ("complete silence","total silence","no audio","silent video"):
            mute=True
        if part in ("both characters remain silent throughout","all characters remain silent","all characters remain silent throughout"):
            quiet=True
        m=re.fullmatch(r"(?:no|without|no spoken)\s+(.+?)(?: throughout(?: the (?:video|clip))?)?",part)
        if not m: continue
        terms=set(re.split(r"\s*(?:,\s*(?:and |or )?|\s+(?:and|or)\s+)",m[1]))
        if terms-{"dialogue","dialog","speech","talking","spoken words","music","background music","singing","vocalizations","narration","vocals","voiceover"}:
            continue
        music |= bool(terms & {"music","background music"})
        voices |= bool(terms & {"dialogue","dialog","speech","talking","spoken words"})
        quiet |= voices and "singing" in terms and "vocalizations" in terms
    def field(src,key,value):
        pattern=r"(?im)^[ \t]*"+key+r"[ \t]*:[^\r\n]*"
        row=key+": "+value
        if re.search(pattern,src):
            return re.sub(pattern,lambda _:row,src,count=1)
        return row+"\n"+src
    if mute or music:
        text=field(text,"non_diegetic_music","N/A")
    if mute:
        return field(text,"overall_soundscape","N/A")
    if voices or quiet:
        m=re.search(r"(?im)^[ \t]*overall_soundscape[ \t]*:([^\r\n]*)",text)
        ambience=m[1].strip() if m else ""
        if ambience.lower().rstrip(".") in ("none","n/a"): ambience=""
        cue="No dialogue, speech, singing or vocalizations." if quiet else "No dialogue or speech."
        if cue.lower() not in ambience.lower():
            text=field(text,"overall_soundscape",(ambience.rstrip(".")+"."+" " if ambience else "")+cue)
    return text


def _ng8_visible_refs(schedule, original, count):
    import re
    aliases={int(i):a.strip() for i,a in re.findall(
        r"(?im)^[ \t]*(?:image|picture)\s+(\d+)\s+is\s+([^.,\r\n]+)", original)}
    tag=re.compile(r"<Picture (\d+)>")
    leave=r"(?:exits?|leaves?|walks? out of|moves? out of|runs? out of|steps? out of|disappears? from)\s+(?:the\s+)?(?:frame|scene|view|shot)\b"
    active={}
    out=[]
    for line in schedule.splitlines():
        ids={int(i) for i in tag.findall(line)}
        if not line.strip() or any(i<1 or i>count for i in ids):
            out.append(line)
            continue
        for i in sorted(ids):
            name=aliases.get(i,"")
            if len(name)>48 or not re.fullmatch(r"[\w '-]+",name) or not re.search(
                re.escape(name)+r"\s+<Picture "+str(i)+">",schedule,re.I):
                name=""
            active[i]=(name+" " if name else "")+f"<Picture {i}>"
        missing=[v for i,v in active.items() if i not in ids]
        if missing:
            line=line.rstrip()+(" " if line.rstrip().endswith((".", "!", "?")) else ". ")
            line+=" and ".join(missing)+(" remains" if len(missing)==1 else " remain")+" visible."
        out.append(line)
        for i,label in list(active.items()):
            token=re.escape(f"<Picture {i}>")
            name=aliases.get(i,"")
            subject=token
            if name and label.startswith(name+" "):
                subject=r"(?:"+token+r"|\b"+re.escape(name)+r"\b)"
            size=r"""(?:\s+(?:\d+(?:\.\d+)?\s*(?:cm|mm|m|ft|in|'\d+")|\([^)]*\)))*"""
            if re.search(subject+size+r"\s+"+leave,line,re.I):
                del active[i]
    return "\n".join(out)


def _ng8_continuous(mode, user, scene, schedule):

    # Manual override
    if mode != "Auto":
        return mode == "Continuous"

    def detect(text):

        t = re.sub(r"\s+", " ", text.lower())

        t = re.sub(
            r"\b(?:do not|don't|never)\s+cut\b",
            "no cuts",
            t
        )

        # Explicit continuous shot instructions
        if re.search(
            r"\b(?:no cuts?|without (?:any )?cuts?|uncut|one take|"
            r"(?:single|one|continuous|uninterrupted)[ -]"
            r"(?:continuous )?(?:shot|take))\b",
            t
        ):
            return True

        # Multiple shots and explicit cuts
        if re.search(
            r"\[shot\s*(?:[2-9]|\d{2,})\]|"
            r"\b(?:cuts? (?:to|away|back)|"
            r"(?:hard|jump|match|smash) cuts?|"
            r"(?:multiple|separate|distinct|two|three|[2-9]) shots)\b",
            t
        ):
            return False

        return None

    # User instructions take priority
    result = detect(user)

    # Otherwise inspect effective conditioning
    if result is None:
        result = detect(schedule + "\n" + scene)

    # Default to continuous generation
    return True if result is None else result


def _ng8_era_plan(prompt, seconds):
    """Plan an ordered prose list, leaving ambiguous or explicitly timed prompts alone."""
    text = " ".join(prompt.split())
    if not re.search(r"\b(?:histor\w*|eras?|centuries|chronologically|through time)\b", text, re.I):
        return []
    if re.search(r"\b(?:at|for|last|first|final|over)\s+(?:the\s+)?\d+(?:\.\d+)?\s*(?:s|secs?|seconds?)\b|\d+:\d\d", text, re.I):
        return []
    seq = re.search(
        r"\b(?:progress|travel|move|journey|advance|continue|pass|evolve)(?: chronologically)? through (?=[^.!?]*[,;→])"
        r"([^.!?]+)|\b(?:eras|periods|epochs)(?: in order)?\s*:\s*([^.!?]+)", text, re.I)
    if not seq:
        return []
    items = [x.strip() for x in re.split(r"\s*(?:,|;|→)\s*(?:and\s+)?|\s+(?:and|then)\s+",
                                        seq[1] or seq[2], flags=re.I)]
    if len(items) < 3 or any(not x or len(x.split()) > 9 for x in items):
        return []
    opening = re.search(r"\b(?:begin|start|open) (?:with|in|at|on) ([^.!?]+)", text[:seq.start()], re.I)
    if opening and items[0].lower() not in opening[1].lower():
        items.insert(0, opening[1])
    ending = re.search(r"\b(?:end|finish|close|conclude) (?:with|on|by) ([^.!?]+)", text[seq.end():], re.I)
    frames = round(seconds * 24)
    budget = frames - (min(48, frames // 10) if ending else 0)
    if budget < 48 * len(items):
        return []
    plan = [(round(i * budget / len(items)), item) for i, item in enumerate(items)]
    if ending:
        plan.append((budget, "Final reveal in the last location: " + ending[1]))
    return [(f"{frame / 24:.4f}".rstrip("0").rstrip(".") + "s:", item)
            for frame, item in plan]


def _ng8_era_schedule(schedule, plan):
    rows = schedule.splitlines()
    if len(rows) != len(plan):
        raise ValueError(f"NG8 era plan expected {len(plan)} cues, got {len(rows)}. Retry without cache.")
    result = []
    for (label, _), row in zip(plan, rows):
        action = re.sub(r"^(?:\d+(?:\.\d+)?s:|\[[\d.]+s-[\d.]+s\])\s*", "", row)
        if not action.partition("||")[0].strip() or re.search(r"\[shot\b", action, re.I) and result:
            raise ValueError("NG8 era plan needs one continuous take and one action per cue.")
        result.append(label + " " + action)
    return "\n".join(result)


def _ng8_auto_timeline(prompt):
    """Conservative scene-change detection. A moving camera alone is insufficient."""
    t = " ".join(prompt.lower().split())
    if "||" in t:
        return "explicit states"
    if re.search(r"\banthropochronism\b|\b(?:through|across|between|over) (?:the )?(?:time|ages|centuries|(?:historical )?eras)\b|\b(?:changing|multiple|different|successive|historical) eras\b", t):
        return "time progression"
    periods = re.findall(r"\b(?:\d{3,4}s|\d+(?:st|nd|rd|th)[ -]century|roman|medieval|renaissance|victorian|present[ -]day|near[ -]future)\b", t)
    if len(set(periods)) >= 2:
        return "multiple periods"
    env = r"\b(?:environments?|landscapes?|surroundings|backgrounds?|settings?|scenery|forest|desert|city|village|room|mountains?|seasons?|world|terrain|locations?)\b"
    change = r"\b(?:morph\w*|transform\w*|evolv\w*|changes? into|becomes?|turns? into|shifts? (?:into|from)|transitions? (?:into|from|through|between))\b"
    if re.search(env+r"[^.!?]{0,65}"+change+"|"+change+r"[^.!?]{0,65}"+env, t):
        return "environment change"
    return ""


def _ng8_transition_state(raw):
    """Recognize only the optional terminal field, never words inside the state."""
    state, sep, marker = raw.partition("||")
    return state.strip(), bool(sep and marker.strip().upper() == "TRANSITION")


def _ng8_safe_states(schedule):
    def brief_reveal(action):
        # Restrict inference to the opening sentence of point cues.
        cue = re.match(r'^\s*\d+(?:\.\d+)?s:\s*(.*)', action)
        if not cue or re.search(r'["“”]|\b(?:gradually|slowly|slow|continuous\w*|throughout|over \d+|\d{1,3}(?:\.\d+)?\s*(?:s|seconds?))\b', cue[1], re.I):
            return False
        first = re.split(r'[.!?]', cue[1], 1)[0]
        return bool(re.search(
            r'^(?:(?:the )?camera (?:moves|glides|drifts|pushes|passes|tracks|travels)|'
            r'(?:moving|passing|gliding|pushing|drifting)) (?:through|behind|past) .{1,90}?'
            r'(?:,\s*the scene (?:enters|shifts to|transitions to)| into|,\s*(?:revealing|emerging into)) '
            r'.{0,90}\b(?:parlou?r|room|home|hall|villa|courtyard|house|apartment|cottage|chamber|banquet|plaza|street|village)\b',
            first, re.I))

    print("[NG8] Auto entrance detection active")
    # Do not repeat quoted lines, one-off gestures or malformed metadata.
    safe = []
    for row in schedule.splitlines():
        action, sep, state = row.partition("||")
        visual, marked = _ng8_transition_state(state)
        if marked:
            state = visual
        if sep and re.search(r'["“”]|\[shot\b|\|\||\b(?:high[ -]?fives?|waves?|says?|speaks?|shouts?|asks?|dialogue|jumps?|claps?|enters?|exits?|camera|transitions?)\b', state, re.I):
            row = action.rstrip() + " || NONE"
        elif sep and not marked and visual and visual.lower() not in ('none', 'n/a') and brief_reveal(action):
            row = row.rstrip() + " || TRANSITION"
            print("[NG8] Inferred entrance", action.split(":", 1)[0])
        safe.append(row)
    return "\n".join(safe)


def _ng8_persist(schedule, frames, size, step, seconds):
    """Split declared states at retained boundaries and end marked entrances early."""
    import math
    rows = []
    pattern = r'(?:(\d+(?:\.\d+)?)s:|\[([\d.]+)s-([\d.]+)s\])\s*(.*)'
    for line in schedule.splitlines():
        match = re.fullmatch(pattern, line.strip())
        if not match:
            raise ValueError("Persistent mode requires one timed cue per line.")
        point, start, stop, body = match.groups()
        action, _, state = body.partition("||")
        visual, transition = _ng8_transition_state(state)
        state = visual if transition else state.strip()
        if re.search(r'\[shot\b|\|\||["“”]', state, re.I):
            raise ValueError("Use a plain visual state after || without shots or quotes.")
        rows.append((float(point or start), float(stop) if stop else None,
                     line.split("||")[0].rstrip(), state, transition))
    result = []
    missing = []
    # Same fixed geometry as enhance(): prefix=39, skip_tail=True, 24 fps.
    # Last window can shift left. Its new content still follows the previous retained end.
    boundaries = [math.ceil((end - 17) * 10000 / 24) / 10000
                  for end in range(size, frames, step)]
    for i, (start, stop, original, state, transition) in enumerate(rows):
        next_at = rows[i+1][0] if i+1 < len(rows) else seconds
        if next_at <= start or (stop is not None and stop <= start):
            raise ValueError("Persistent mode requires ascending cues inside the duration.")
        limit = min(next_at, stop if stop is not None else seconds)
        points = [t for t in boundaries if start < t and t + .05 < limit]
        # Never extend a transition past an earlier retained boundary. Do not
        # split short cues or create near-duplicate labels at a boundary.
        if transition and state and state.lower() not in ("none", "n/a"):
            handoff = round(start + 1.5, 4)
            if handoff + .05 < (points[0] if points else limit):
                points.insert(0, handoff)
        if not points or not state or state.lower() in ('none', 'n/a'):
            result.append(original)
            if points and not state:
                missing.append(start)
            continue
        if stop is not None and stop > next_at and i+1 < len(rows):
            raise ValueError("Persistent ranges must not overlap.")
        if stop is not None:
            original = f"[{start:g}s-{points[0]}s]" + original.partition("]")[2]
        result.append(original)
        for j, t in enumerate(points):
            label = f"{t}s:"
            if stop is not None:
                end = points[j+1] if j+1 < len(points) else stop
                label = f"[{t}s-{end}s]"
            result.append(f"{label} {state}")
    if missing:
        print("[NG8] Missing || state at seconds", missing, "- kept these actions unchanged.")
    if not missing and len(result) == len(rows):
        print("[NG8] No eligible states crossed a boundary. Original cue timing retained.")
    print("[NG8] Persistent continuation cues:", len(result)-len(rows))
    return "\n".join(result)


class NG8OpenWebUI:
    CATEGORY = "NG8/Open WebUI"
    FUNCTION = "enhance"
    RETURN_TYPES = ("STRING", "STRING", "STRING", "FLOAT", "STRING", "STRING", "INT", "BOOLEAN")
    RETURN_NAMES = ("enhanced_prompt", "original_prompt", "statistics", "duration", "global_prompt", "prompt_schedule", "window_frames", "continuous_shot")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "server_override": ("STRING", {"default": "", "placeholder": "Optional trusted HTTPS URL (shared in workflow)"}),
            "model": ("STRING", {"default": ""}),
            "skills": ("STRING", {"default": "", "placeholder": "Comma-separated skill IDs"}),
            "system_prompt": ("STRING", {"multiline": True, "default": "", "dynamicPrompts": False}),
            "user_prompt": ("STRING", {"multiline": True, "default": "", "dynamicPrompts": False}),
            "temperature": ("FLOAT", {"default": 0.3, "min": 0, "max": 2, "step": 0.05}),
            "thinking": ("BOOLEAN", {"default": False}),
            "max_tokens": ("INT", {"default": 512, "min": 1, "max": 65536}),
            "timeout": ("INT", {"default": 180, "min": 1, "max": 3600}),
            "bypass": ("BOOLEAN", {"default": False}),
            "cache": ("BOOLEAN", {"default": True}),
            "window_frames": ("INT", {
                "default": 124,
                "min": 73,
                "max": 362,
                "step": 17,
                "tooltip": "Manual window size when auto_window is disabled. Limited by max_window_frames."
            })
        }, "optional": {
            "auto_window": ("BOOLEAN", {
                "default": True,
                "tooltip": "Automatically calculate H3 window size from video duration. When enabled, window_frames is the maximum allowed window size."
            }),
            "max_window_frames": ("INT", {
                "default": 192,
                "min": 73,
                "max": 362,
                "step": 17,
                "tooltip": "Maximum temporal window your GPU handles comfortably at the selected resolution. Applies to automatic and manual modes. 124 = 5.17s, 192 = 8s, 243 = 10.13s, 362 = 15.08s."
            }),
            "shot_mode": (
                ["Auto", "Continuous", "Multiple Shots"],
                {
                    "default": "Auto",
                    "tooltip": "Automatically detect camera cuts and multiple shots from the user prompt and effective schedule, or manually force the desired behavior."
                }
            ),
            "timeline_mode": (["Auto", "Actions", "Persistent"], {
                "default": "Auto",
                "tooltip": "Auto detects era and environment changes. Persistent repeats only visual state after || at H3 window boundaries. Requires prefix 39, skip_tail on, full final window, 24 fps. No Extend Video."
            }),
            "images": ("IMAGE",),
            "duration": ("FLOAT", {
                "forceInput": True,
                "min": 1,
                "tooltip": "Manual duration in seconds. Explicit prompt duration overrides this value."
            })
        }}

    @classmethod
    def IS_CHANGED(cls, cache=True, bypass=False, **kwargs):
        return 0 if cache or bypass else float("nan")

    def enhance(self, server_override, model, skills, system_prompt, user_prompt,
                temperature, thinking, max_tokens, timeout, bypass, cache,
                images=None, duration=None, window_frames=124, auto_window=True, max_window_frames=192, shot_mode="Auto", timeline_mode="Auto"):

        seconds, duration_source = resolve_duration(user_prompt, duration)


        # NG8 automatic temporal window sizing
        fps = 24
        carry_prefix_frames = 39
        skip_tail_frames = 17
        overlap = carry_prefix_frames + skip_tail_frames

        frames = max(5, round(seconds * fps))
        frames += (5 - frames) % 17


        # NG8 hardware-aware temporal sizing
        cap = max_window_frames

        valid = range(73, 363, 17)

        if cap not in valid or (
            not auto_window and window_frames not in valid
        ):
            raise ValueError(
                "Use 73 to 362 frames in increments of 17."
            )

        overlap = 56

        def windows(size):
            stride = size - overlap
            return max(
                1,
                (frames - overlap + stride - 1) // stride
            )

        if auto_window:
            window_frames = next(
                w for w in valid
                if windows(w) == windows(cap)
            )

        elif window_frames > cap:
            print(
                f"[NG8 Temporal] Manual window {window_frames} "
                f"limited to GPU maximum {cap}"
            )
            window_frames = cap

        step = window_frames - overlap
        window_count = windows(window_frames)

        print(
            f"[NG8 Temporal] Duration: {seconds:g}s | "
            f"Frames: {frames} | "
            f"Max: {cap} | "
            f"Window: {window_frames} | "
            f"Windows: {window_count} | "
            f"Auto: {auto_window}"
        )


        # NG8 frame-aware temporal scheduling
        # 24 FPS, prefix 39, skip_tail 17, full final window

        def ng8_cues(n=0):
            spans = []
            prev = 0

            for i in range(window_count):

                end = min(
                    frames,
                    window_frames + i * step
                )

                stop = min(
                    round(seconds * 24),
                    end - (17 if end < frames else 0)
                )

                spans.append(
                    (prev, max(1, stop - prev))
                )

                prev = end - (
                    1 if window_frames == 73 else 0
                )

            counts = [1] * len(spans)

            target = n or max(
                len(spans),
                round(seconds / 2.5)
            )

            # Allocate additional actions according to
            # available generation time in each window.

            for _ in range(target - len(spans)):

                k = max(
                    range(len(spans)),
                    key=lambda j: spans[j][1] / counts[j]
                )

                counts[k] += 1

            return [
                f"{(a + j * width // count)/24:.4f}"
                .rstrip("0").rstrip(".") + "s:"
                for (a, width), count in zip(spans, counts)
                for j in range(count)
            ]

        manual = split_h3_prompt(_ng8_clean_tags(user_prompt))[1]

        import re as _shot_re
        _multi = (window_count > 1 and not manual and not bypass and
                  (shot_mode == "Multiple Shots" or
                   (shot_mode == "Auto" and
                    (_shot_re.search(r"\b(?:[2-9]|[1-9]\d+|two|three|four|five|six|seven|eight|nine|ten)\s+(?:distinct\s+|separate\s+)?shots\b",user_prompt,_shot_re.I)
                     or not _ng8_continuous(shot_mode,user_prompt,"","")))))
        _labels = list(ng8_cues(window_count)) if _multi else []
        if _multi and len(_labels)!=window_count:
            raise ValueError("NG8: expected one label per window")

        _nref = len(images) if images is not None and not bypass and (
            "ng8-minimax-h3-temporal-r2v" in str(skills).lower()) else 0
        if _nref:
            system_prompt = (system_prompt or "") + (
                "\nNG8 metadata extension. First inspect all pictures for printed numerical measurements, "
                "including vertical SIZE REFERENCE diagrams. Use a standing figure's vertical size as height. "
                "Use user-provided heights first. Keep approximate units. Never infer scale from pixels. "
                "Before the visual paragraph output exactly one [References] block, closed with [/References]. "
                f"Inside write exactly {_nref} rows, one per picture in input order. "
                "Row format: <Picture N> | character name | physical height with units. "
                "Use N/A for missing heights or noncharacters. No sample values or extra prose. "
                "Use this block for heights instead of repeating them in actions. "
                "Keep character names and picture tags in their timed actions. "
                "The block is separate from the untimed visual paragraph.\n")

        reason = _ng8_auto_timeline(user_prompt) if timeline_mode == "Auto" else ""
        eligible = window_count > 1 and not _multi and shot_mode != "Multiple Shots"
        persistent = eligible and (timeline_mode == "Persistent" or bool(reason))
        era_plan = (_ng8_era_plan(user_prompt, seconds)
                    if eligible and not manual and not bypass and timeline_mode != "Actions" else [])
        if era_plan:
            persistent = True
            reason = "ordered era plan"
            print("[NG8] Era plan:", " | ".join(t + " " + a for t, a in era_plan))
        selected = "Persistent" if persistent else "Actions"
        if not eligible:
            selected = "single window" if window_count == 1 else "independent shots"
        print(f"[NG8] timeline_mode={timeline_mode} -> {selected}" +
              (f" ({reason})" if persistent and reason else ""))

        def finish(text, stats):
            text = _ng8_restore_audio(_ng8_clean_tags(text), user_prompt)
            heights = {}
            if _nref:
                text, heights = _ng8_heights(text,_nref)

            scene, schedule = split_h3_prompt(text)

            if manual:

                schedule = (
                    manual
                    if bypass
                    else _ng8_merge_cues(
                        manual,
                        schedule
                    )
                )

                if not bypass:
                    text = scene.rstrip() + "\n\n" + schedule

            elif _multi:
                schedule = _ng8_group_shots(schedule, _labels, user_prompt)
                text = scene.strip() + "\n\n" + schedule
                print("[NG8] Grouped shots:", len(_labels))

            elif era_plan:
                schedule = _ng8_era_schedule(schedule, era_plan)
            elif not bypass and window_count > 1:

                rows = schedule.splitlines()

                if len(rows) < window_count:
                    raise ValueError(
                        "NG8 needs at least one timed action "
                        "per window. Check the model output "
                        "or supply explicit timestamps."
                    )

                labels = ng8_cues(len(rows))

                actions = [
                    re.sub(
                        r"^(?:\d+(?:\.\d+)?s:|\[[^]]+\])\s*",
                        "",
                        x
                    )
                    for x in rows
                ]

                if (
                    any(not x for x in actions)
                    or len(set(labels)) != len(labels)
                ):
                    raise ValueError(
                        "NG8 invalid or crowded timed actions."
                    )

                schedule = "\n".join(
                    t + " " + a
                    for t, a in zip(labels, actions)
                )

            schedule = _ng8_clean_tags(schedule)
            # A single window bypasses H3's timeline
            # processing. Restore complete conditioning.

            if window_count > 1:
                continuous = False if _multi else _ng8_continuous(
                    shot_mode,
                    user_prompt,
                    scene,
                    schedule
                )
                if continuous and _nref and schedule:
                    updated = _ng8_visible_refs(schedule, user_prompt, _nref)
                    if updated != schedule:
                        schedule = updated
                        text = scene.rstrip()+"\n\n"+schedule
            if persistent and schedule:
                if continuous:
                    if timeline_mode == "Auto":
                        schedule = _ng8_safe_states(schedule)
                    schedule = _ng8_persist(schedule, frames, window_frames, step, seconds)
                else:
                    print("[NG8] Independent schedule detected. Continuations disabled.")
                    schedule = "\n".join(row.split("||")[0].rstrip() for row in schedule.splitlines())
                text = scene.rstrip()+"\n\n"+schedule
            if heights and schedule:
                if window_count > 1:
                    scene = _ng8_height_block(scene,schedule,heights,user_prompt)
                else:
                    for n,v in heights.items():
                        tag=f"<Picture {n}>"
                        if tag in schedule:
                            scene += f"\nStanding height of {tag}: {v}."
                text = scene.rstrip()+"\n\n"+schedule
            if window_count == 1:

                if schedule:
                    scene = (
                        scene
                        + "\n\nTimeline:\n"
                        + schedule
                    )

                    schedule = ""

                print(
                    "[NG8] One window: complete conditioning"
                )

            elif schedule:

                print(
                    "[NG8] Effective schedule:\n"
                    + schedule
                )

            if window_count == 1:
                continuous = False if _multi else _ng8_continuous(
                    shot_mode,
                    user_prompt,
                    scene,
                    schedule
                )

            print(
                f"[NG8] shot_mode={shot_mode} "
                f"continuous_shot={continuous}"
            )

            if duration_source != "default":
                info = {"status": stats} if bypass else json.loads(stats)
                info["duration_seconds"] = seconds
                info["duration_source"] = duration_source
                stats = json.dumps(info)

            return {
                "ui": {
                    "ng8_preview": [text],
                    "ng8_stats": [stats]
                },
                "result": (text, user_prompt, stats, seconds, scene, schedule, window_frames, continuous)
            }
        if bypass:
            return finish(user_prompt, "Bypassed")
        base = endpoint(server_override)
        if not model.strip():
            raise ValueError("Choose a model using Refresh / select or enter a model ID.")
        start = time.monotonic()
        messages = []

        if duration is not None:
            system_prompt = system_prompt.rstrip() + (
                f"\nThe total video duration is {seconds:g} seconds. "
                "Ensure all described actions fit within this duration. "
                "Preserve explicitly supplied timestamps, action sequences, "
                "audio instructions, sound effects and directional cues. "
                "Do not extend the requested duration."
            )

        # NG8 dynamic temporal generation awareness
        if _multi:
            system_prompt += (
                "\nIndependent shots. Return one untimed shared visual paragraph without names, characters or picture tags. "
                "Then write exactly one line per label below. Copy each label exactly once. "
                "Keep all actions and ending poses within their assigned shot. Use the supplied names and "
                "original <Picture N> references. Do not infer species from costumes or accessories. "
                "Write each visible character's exact name followed by their picture tag. Record known standing heights "
                "in the requested reference block when enabled, otherwise in relevant shots. "
                "Never invent dimensions. For shared shots preserve relative standing scale before crouching. "
                "Keep offscreen characters unnamed. Preserve solo framing, actions and gaze directions. "
                "Finish with overall_soundscape and non_diegetic_music fields. Keep audio events in their own shot.\n"
                + "\n".join(f"{t} [Shot {i}]" for i,t in enumerate(_labels,1)))
        elif frames > window_frames:
            system_prompt = system_prompt.rstrip() + (
                f"\n\nTEMPORAL GENERATION AWARENESS\n"
                f"Video duration: {seconds:g} seconds.\n"
                f"Frame rate: {fps} FPS.\n"
                f"Total generated frames: {frames}.\n"
                f"Temporal window size: {window_frames} frames "
                f"({window_frames / fps:.2f} seconds).\n"
                f"Estimated window count: {window_count}.\n"
                f"Carried motion: {carry_prefix_frames} frames.\n"
                f"Normal window advancement: {step / fps:.2f} seconds.\n"
                "The final window may overlap more.\n"
                "Plan natural choreography across overlapping windows. "
                "Allow complex actions and transformations sufficient "
                "time to develop. Maintain physical continuity, "
                "subject identity and established motion. "
                "Avoid restarting completed actions. "
                "Keep all persistent visual characteristics in the "
                "global description before the first timestamp. "
                "Use absolute timestamps in seconds throughout the "
                "entire video. Never reset timestamps between windows. "
                "Preserve every explicitly supplied timestamp. "
                "When timestamps are absent, create a logical timeline "
                "using one timestamped action per line in 0s: format. "
                "Never start a new action at the video endpoint. "
                "Do not include frame counts, generation windows or "
                "internal calculations in the finished prompt."
            )


        if era_plan:
            system_prompt += (
                "\nMandatory chronological plan. Write an untimed paragraph of invariant visual style "
                "and camera behavior, then the two audio fields. Use exactly one timed line per entry "
                "below, with [Shot 1] only on the first timed line. Expand each entry into a distinct "
                "celebration or activity appropriate to the user's theme. Keep each era in its own "
                "slot until the next label. No additional eras, cuts or epilogue. Keep a final camera "
                "tilt grounded in its location. Never turn a view of the sky into space travel unless requested.\n"
                + "\n".join(t + " " + a for t, a in era_plan))
        elif window_count > 1 and not manual and not _multi:

            system_prompt += (
                "\nFor this render use these exact cue "
                "labels in order: "
                + " ".join(ng8_cues())
                + "\nWrite a persistent visual description "
                "first, including subject, setting, camera "
                "and ongoing motion. "
                "Then write one action per label on its "
                "own line. Advance the action only once. "
                "End on a visible pose. "
                "Put general audio fields on separate "
                "lines after the actions."
            )

        if persistent and timeline_mode == "Auto":
            system_prompt += (
                "\nFor action-only beats such as a high five, speech or gesture use || NONE. "
                "For scene changes and lasting environments give only the visible surroundings after ||."
            )
        if persistent:
            system_prompt += (
                "\nNG8 persistent output format. Global paragraph contains only invariant visual style "
                "and camera behavior. Keep each timestamp and its full action on one line. "
                "At the end of EACH timed line append a literal || followed by a short standalone "
                "description of the visible scene AFTER that action, including setting, era and "
                "relevant picture tags. Preserve supplied states. No transitions, shot labels, "
                "speech, sound, one-time gestures or camera commands after ||. Use || NONE if "
                "there is no lasting visual state. Do not add timestamps. "
                "Only for a brief one-time entrance or reveal into a DIFFERENT environment, "
                "append a third field: action || established visual state || TRANSITION. "
                "Describe the destination including ongoing activity, without repeating the entrance. "
                "The node switches to that state within 1.5 seconds. Never use this marker for "
                "explicitly timed or gradual transformations, continuous movement within a scene, "
                "character entrances, gestures, speech, or NONE. Keep user-supplied fields intact."
            )
        if era_plan:
            system_prompt += (
                "\nFor this plan include people, key props and ongoing activity in each lasting state. "
                "Mark only brief changes of environment, never the opening or final tilt. "
                "Preserve the subject of the final reveal in the last state.")
        elif persistent and not manual and reason in ("time progression", "multiple periods"):
            system_prompt += (
                "\nAllocate the total duration evenly across the requested eras first. Spend extra "
                "labels on ongoing activity in the same era. Reserve only the final label for a closing reveal.")
        if system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt})
        content = user_prompt
        if images is not None:
            if images.ndim != 4 or images.shape[-1] not in (3, 4):
                raise ValueError("Expected an RGB or RGBA ComfyUI image batch.")
            if images.shape[0]:
                content = [{"type": "text", "text": user_prompt}]
                content.extend(picture(frame) for frame in images)
        messages.append({"role": "user", "content": content})
        payload = dict(model=model.strip(), messages=messages, stream=False,
                       skill_ids=list(dict.fromkeys(s.strip() for s in skills.split(",") if s.strip())),
                       temperature=temperature, think=thinking, max_tokens=max_tokens)
        data = api(base, "/api/chat/completions", payload, timeout)
        try:
            choice = data["choices"][0]
            text = choice["message"]["content"]
            if not isinstance(text, str) or not text.strip():
                raise ValueError
        except (KeyError, IndexError, TypeError, ValueError):
            raise RuntimeError("No text returned. Check model access and output token limit.") from None
        if choice.get("finish_reason") == "length":
            raise RuntimeError("Response truncated. Increase max_tokens.")
        if text.lstrip().startswith("<think>"):
            text = text.partition("</think>")[2]
            if not text.strip():
                raise RuntimeError("No final answer after thinking. Increase max_tokens.")
        usage = data.get("usage") or {}
        stats = json.dumps({"seconds": round(time.monotonic()-start, 3),
            **{k:v for k,v in usage.items() if k in ("prompt_tokens","completion_tokens",
            "response_token/s","total_tokens","prompt_eval_duration","eval_duration")
            and isinstance(v,(float,int))}})
        return finish(text.strip(), stats)


NODE_CLASS_MAPPINGS = {"NG8OpenWebUI": NG8OpenWebUI}
NODE_DISPLAY_NAME_MAPPINGS = {"NG8OpenWebUI": "NG8 Open WebUI"}

try:
    from server import PromptServer
except ImportError:
    PromptServer = None

if PromptServer is not None and getattr(PromptServer, "instance", None) is not None:
    from aiohttp import web

    @PromptServer.instance.routes.post("/ng8-openwebui/catalog")
    async def catalog_route(req):
        try:
            body = await req.json()
            result = await asyncio.to_thread(catalog, body.get("override", ""))
            return web.json_response(result)
        except (ValueError, RuntimeError) as exc:
            return web.json_response({"error": str(exc)}, status=400)
        except Exception:
            return web.json_response({"error": "Catalog unavailable."}, status=400)

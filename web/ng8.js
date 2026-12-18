import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

function selectOptions(node, data) {
    const widget = name => node.widgets.find(w => w.name === name);
    const dlg = document.createElement("dialog");
    dlg.style.cssText = "background:#202228;color:#eee;padding:22px;border:1px solid #666;border-radius:12px;max-height:80vh;overflow:auto";
    const add = (tag, text) => {
        const el = document.createElement(tag);
        if (text) el.textContent = text;
        dlg.append(el);
        return el;
    };
    add("h3", "Open WebUI model");
    const model = add("select");
    model.style.maxWidth = "75vw";
    model.add(new Option("Choose a model", ""));
    for (const id of data.models) model.add(new Option(id, id));
    model.value = widget("model").value;
    add("h3", "Skills");
    const current = widget("skills").value.split(",").map(s => s.trim()).filter(Boolean);
    const boxes = [];
    for (const id of new Set([...current,...data.skills])) {
        const row = add("label");
        row.style.display = "block";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.value = id;
        box.checked = current.includes(id);
        boxes.push(box);
        row.append(box, document.createTextNode(" " + id + (data.skills.includes(id) ? "" : " (unavailable)")));
    }
    add("hr");
    add("button","Apply").onclick = () => {
        if (!model.value) return alert("Choose a model first.");
        node.graph?.beforeChange?.();
        for (const [name,value] of Object.entries({model:model.value, skills:boxes.filter(b => b.checked).map(b=>b.value).join(", ")})) {
            const w = widget(name);
            w.value = value;
            w.callback?.(value);
        }
        node.graph?.afterChange?.();
        node.setDirtyCanvas(true,true);
        dlg.close();
    };
    add("button","Cancel").onclick = () => dlg.close();
    dlg.onclose = () => dlg.remove();
    document.body.append(dlg);
    dlg.showModal();
}

app.registerExtension({
    name: "NG8.OpenWebUI",
    async beforeRegisterNodeDef(type, def) {
        if (def.name !== "NG8OpenWebUI") return;
        const created = type.prototype.onNodeCreated;
        const executed = type.prototype.onExecuted;
        type.prototype.onNodeCreated = function(...args) {
            const ret = created?.apply(this,args);
            this.addWidget("button","Refresh / select model and skills",null,async () => {
                try {
                    const override = this.widgets.find(w => w.name === "server_override").value;
                    const r = await api.fetchApi("/ng8-openwebui/catalog", {
                        method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({override})
                    });
                    const json = await r.json();
                    if (!r.ok) return alert(json.error || "Catalog unavailable.");
                    selectOptions(this,json);
                } catch { alert("Unable to open the model and skill list. Check the ComfyUI server."); }
            },{serialize:false});
            const durationLabel = document.createElement("div");
            durationLabel.textContent = "Duration: Waiting for execution";
            durationLabel.style.cssText =
                "width:100%;height:26px;line-height:26px;" +
                "background:#181a20;color:#aab2bd;" +
                "font:bold 13px monospace;padding:5px 8px;" +
                "box-sizing:border-box;border-radius:4px;";

            this.ng8Duration = durationLabel;

            this.addDOMWidget(
                "ng8_duration",
                "text",
                durationLabel,
                {
                    serialize:false,
                    hideOnZoom:true,
                    getMinHeight:()=>26,
                    getMaxHeight:()=>26
                }
            );

            const area = document.createElement("textarea");
            area.readOnly = true;
            area.placeholder = "Enhanced prompt preview";
            area.style.cssText = "width:100%;height:100%;resize:none;background:#181a20;color:#eee;font:13px sans-serif;box-sizing:border-box";
            this.ng8Area = area;
            this.addDOMWidget("ng8_preview","text",area,{serialize:false,hideOnZoom:true});
            this.setSize([Math.max(440,this.size[0]),Math.max(610,this.size[1])]);
            return ret;
        };
        type.prototype.onExecuted = function(msg) {
            executed?.apply(this,arguments);
            if (this.ng8Area) this.ng8Area.value = msg.ng8_preview?.[0] || "";

            if (this.ng8Duration) {
                try {
                    const stats = JSON.parse(msg.ng8_stats?.[0] || "{}");
                    const seconds = stats.duration_seconds;
                    const source = stats.duration_source;

                    const labels = {
                        prompt: "Prompt",
                        manual: "Manual",
                        timeline: "Timeline",
                        default: "Default"
                    };

                    const colors = {
                        prompt: "#78e08f",
                        manual: "#82bfff",
                        timeline: "#f6c85f",
                        default: "#aab2bd"
                    };

                    if (seconds != null) {
                        this.ng8Duration.textContent =
                            `Duration: ${seconds}s [${labels[source] || source}]`;

                        this.ng8Duration.style.color =
                            colors[source] || "#eeeeee";
                    } else {
                        this.ng8Duration.textContent =
                            "Duration: No duration data";
                        this.ng8Duration.style.color = "#aab2bd";
                    }
                } catch {
                    this.ng8Duration.textContent = "Duration: Unavailable";
                    this.ng8Duration.style.color = "#aab2bd";
                }

                this.setDirtyCanvas(true, true);
            }
        };
    }
});

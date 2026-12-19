"""本机安装检查，只读所选 MaaFgo 文件夹。"""
from __future__ import annotations
import platform,traceback
from collections import Counter
from pathlib import Path
from config_store import DATA,VERSION,atomic
from vision import Vision
from catalog import Catalog
from formation_matcher import Maa
from csv_schedule import normalized,equip_info
from formation_changer import template_set,TEA

def inspect_install(c,s):
    notes=["BBC-Watch "+VERSION+" 本机检查","Python "+platform.python_version(),"CSV 指纹 "+s.digest[:12]]
    errors=[]
    import ember_handler,team_files
    try:
        ember_handler.files(c)
        notes.append("种火整理 · 找到逐张流程，尚需实机验证。")
    except Exception as e:
        notes.append("种火整理 · "+str(e))
        if c["ember"]=="store": errors.append(notes[-1])
    try:
        db=team_files.lookup(c)
        ids={str(int(m.sid)) for seg in s.segments for m in seg.members if m.slot<=3}
        missing=sorted(k for k in ids if len(db.get(k,[]))!=1)
        notes.append(f"BBC 自有前排 · {len(ids)} 个 ID，无法唯一匹配 {len(missing)} 个。"+" ".join(missing))
    except Exception as e: notes.append("BBC 国服索引 · "+str(e))
    schedule=s.segments
    extra="\n".join(notes[3:])
    groups=Counter((x.support_slot,x.support_kind) for x in schedule)
    notes.append("，".join(f"第 {slot} 位 · {kind} {v} 段" for (slot,kind),v in groups.items()))
    notes.append(f"自有位置 · {sum(bool(x.grand_slots) for x in schedule)} 段有冠位礼装要求，"
                 f"{sum(not x.grand_slots for x in schedule)} 段仅使用普通礼装。")
    all_members=[item for seg in schedule for item in seg.members]
    targets=Counter(int(m.sid) for m in all_members if equip_info(m.grand)[0])
    names={int(m.sid):m.name for m in all_members}
    if targets:
        notes.append("排班要求的冠位礼装 · "+"，".join(
            f"{names[sid]}（ID {sid}）{count} 段" for sid,count in targets.most_common()))
    try:
        from adb_viewport import vision
        cv,np=vision()
        notes.append("OpenCV "+cv.__version__+" / NumPy "+np.__version__)
        v=Vision(c)
        catalog=Catalog(c,v)
        try:
            m=Maa(c)
            notes.append("从者图标目标档 "+m.template("图标大小检测")[0])
            notes.append("礼装图标目标档 "+m.template("礼装图标大小检测")[0])
            center=m.self_test()
            notes.append(f"空白画面和非空测试头像均已通过，命中中心 {center}。")
            for name in ("礼装筛重置","礼装筛点满破","礼装筛点决定","卸下当前礼装"):
                if not any(v.find(img,False) is not None for img in m.template(name)):
                    errors.append("缺少 "+name+" 的图片")
            notes.append("本机从者识图函数检查完成")
        except Exception as e:
            # 保留出错函数和行号，不输出整个用户安装路径。
            trace=" → ".join(f"{f.name} 第{f.lineno}行" for f in traceback.extract_tb(e.__traceback__)[-5:])
            errors.append(f"本机识图代码或流程 {type(e).__name__} {e}。{trace}")
        members={item.sid:item for seg in s.segments for item in seg.members}
        ce={name for seg in s.segments for item in seg.members for name in (("" if item.manual_normal else item.normal),item.grand) if equip_info(name)[0]}
        notes.append(f"本次核对 {len(members)} 个自有从者 ID 和 {len(ce)} 个礼装条件。")
        if any(m.manual_normal for m in all_members):
            notes.append("其它五星需手动装备，指定从者须已在对应位置。不会核对礼装身份。")
        for sid,item in members.items():
            try:
                obj=catalog.servant(item)
                if normalized(obj["name"])!=normalized(item.name):notes.append(f"同一 ID {sid} · 表内 {item.name} · 本地 {obj['name']}")
                for flag in [False,True]:catalog.portraits(item,flag)
            except Exception as e: errors.append(str(e))
        for name in sorted(ce):
            try:
                item=catalog.equip(name)
                for flag in [False,True]:catalog.equip_img(item,flag)
                row=catalog.items["equip",item.eid]
                for rel in (f'EquipFaces/礼装类别筛选项/{row["filter_tag"]}.png',f'整理礼物盒/{row["rarity"]}星未选中.png'):
                    v.find(rel)
            except Exception as e: errors.append(str(e))
        for name in (*template_set(schedule),
                     *[TEA+part+".png" for part in ("bar_toggle_on","bar_toggle_off","bar_teapot_icon",
                        "toggle_on","toggle_off","popup_frame","popup_teapot_icon")]):
            if v.find(name,False) is None: errors.append(f"缺少模板 {name}")
        if "mash" not in v.marks and any(int(item.sid)==800100 and item.form=="圣骑士" for item in all_members):
            notes.append("本表指定玛修的圣骑士形象，请在使用这些段之前取样。这与戴冠要求分开检查。")
        if "entry" not in v.marks: notes.append("实机前需要设置进本取样点。")
    except Exception as e:
        errors.append(str(e))
    errors=list(dict.fromkeys(errors))
    notes+=["需核对 "+str(len(errors))+" 项",*errors]
    outfile=DATA/"本机检查.txt"
    atomic(outfile,("\n".join(notes)+"\n").encode("utf-8-sig"))
    return f"本机检查发现 {len(errors)} 项待核对。"+(" ".join(errors[:3]) if errors else "基础图库检查通过。未验证实机操作。")+f"\n{extra}\n检查结果保存在 {outfile}"

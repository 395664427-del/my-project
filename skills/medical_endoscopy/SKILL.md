# 消化内镜手术（ESD/EMR）取证要点 / Endoscopy Evidence Guide

1. **参照系切换**：内镜在腔道持续进退偏转，**禁止**套用固定相机逻辑。必须对齐同一**黏膜皱襞、溃疡缘或灼烧点**判断变化；`0.25–1.5s` 内苍白干净黏膜被鲜红液体铺开覆盖即属动态出血，不得因镜头微移否认。
2. **采样密度**：急剧渗涌常在 `0.2–0.5s` 内发生；15s 短片建议 `motion_map` + `3–4s` 窄窗 `dense_frames`（`max_frames=12`，`>=3fps`）抓“前态干净 → 涌出 → 漫淹”。
3. **zoom 纪律**：必传 `coordinate_space="normalized"`，避开黑底 OSD，框内保留干净黏膜对照缘；禁问“是出血还是镜头移动”反向诱导句。
4. **切开与止血 / 糊屏**：区分套管旁伴与真实刀切（组织裂隙加深、白变或烟雾）；未见电凝/夹闭/冲洗降流则止血写无；纯红/紫失焦糊屏单列“无法判断”。

- Align to mucosal folds/ulcer margins (never fixed camera assumptions); use `motion_map` + `3-4s` `dense_frames` (`>=3fps`), neutral questions, and `normalized` ROIs preserving clean mucosal margins.

# 主实验计划与结果：跨源物理地点实体解析与拒识

## 1 研究目标

### 1.1 核心问题

给定来自两个业务系统的两条记录，判断它们是否描述同一个现实中的物理地点，并找出对应关系；如果候选侧不存在这个地点，则输出空集合并拒识。

这不是“两个字段是否相等”的表连接问题，而是**跨源物理地点实体解析**（cross-source physical-place entity resolution）：同一地点在不同系统中可能有不同的名称、地址格式、行政区划写法、字段缺失和结构表达。

**实体粒度约定：**一期、二期和不同组团默认是不同的物理地点实体；不带期次的整体名称（例如“龙湖花园”）表示覆盖其各期的项目级名称或名称族，可以对应多个期次候选。整体名称与期次之间记录为项目包含关系，不等同于期次级 exact match；同名本身不能证明期次、组团或地址级实体相同。

模型的输入由任务配置决定，可以包括两张异构表、字段映射、已有索引或关系信息，以及允许使用的外源地理资产。每种信息的可用范围、使用阶段和是否属于模型输入，必须在新系统的配置与论文中显式记录。

### 1.2 统一输出

对每条查询记录 `q`，候选侧记录集合记为 `B`。系统输出：

- 每个候选对 `(q,b)` 的匹配分数 `p(q,b)`；
- 查询记录对应的候选集合 `S(q)`；
- 拒识结果：`S(q)=∅`。

不预设 1:1。一个查询可以对应多个候选；一个候选也可能与多个查询有关。输出集合必须由验证集确定的阈值和集合规则产生，测试集不得参与调阈值。

## 2 制备跨源数据集
### 2.1 统一字段

两个任务共用同一套统一记录视图：无论原始数据是 SQL、CSV 还是 xlsx，都先映射成下面 10 个字段，再进入候选召回、成对特征与模型。

| 统一字段 | 含义 | 任务 A query（物业处） | 任务 A candidate（房交） | 任务 B query（征收处） | 任务 B candidate（奥格） |
|---|---|---|---|---|---|
| `id` | 源内稳定记录 ID | `village_id` | `愉悦安` | `征收处_填报编码` | `id` |
| `name` | 名称 / 主匹配字段 | `village_name` | `小区名` | `征收处_房屋地址` | `fwxxdz` |
| `area` | 区县 | `area_name` | `区县` | `征收处_房屋所属区县` | `fwssqx` |
| `street` | 行政街道 | `street_name` | 无街道列 → regeo `township` | `征收处_房屋所属街道` | `fwssjd` |
| `address` | 地址 | —（SQL 无此列） | `地址` | —（`name` 即地址） | —（`name` 即地址） |
| `type` | 物业 / 房屋用途 | `property_type` | `物业类型` | `征收处_房屋用途` | `fwyt` |
| `lng` / `lat` | 经纬度（GCJ-02） | asset1（geocode） | asset1（面坐标质心） | asset1（geocode） | asset1（geocode） |
| `coords_trust` | 坐标可信 | asset1 `可信` | asset1 `可信` | asset1 `可信` | asset1 `可信` |
| `poi_district` | 高德区县 | asset1 `高德区县` | asset1 `高德区县` | asset1 `高德区县` | asset1 `高德区县` |

统一视图固定为 10 个字段（`id` / `name` / `area` / `street` / `address` / `type` / `lng` / `lat` / `coords_trust` / `poi_district`），两个任务、两侧同构。`id` 只用于追踪与 mapping，不进入模型特征；`lng` / `lat` / `coords_trust` / `poi_district` 来自 §2.2.1 的 asset1，只有两侧坐标都可信时才计算距离与分档。

A 的查询侧 SQL 没有地址列，`address` 恒空；房交没有街道列，`street` 取面坐标质心 regeo 的 `township`（见 §2.2.1 支线）。B 两侧的 `name` 都是完整房屋地址，`address` 留空。B 的记录另外携带 6 个结构字段（建成年份、层数、管理单位、建设单位、所属单位、业务状态），不进入统一视图，只用于 B 的结构匹配维度（§2.4）。

### 2.2 外源注入
#### 2.2.1 两条注入线

```text
行政地理线

┌────────────────────────────────┐
│ A/B 业务字段                    │
│ A/B 记录里的区县字段            │
│ 去重后约 40 个区县              │
└───────────────┬────────────────┘
                │ 取区县并去重
                ▼
┌────────────────────────────────┐
│ API 参数                        │
│ keywords=区县名（如 渝北区）    │
│ subdistrict=1（查下一级）       │
└───────────────┬────────────────┘
                │ 调用高德行政区划查询 API
                │ GET /v3/config/district
                │ 57 次调用
                ▼
┌────────────────────────────────┐
│ 行政区划查询响应（JSON）        │
│ districts[]                     │
│ 每项 name / adcode /            │
│      level / center             │
│ center="经度,纬度"             │
│ 落盘: 数据/任务A外源数据/        │
│       raw_cache.zip             │
└───────────────┬────────────────┘
                │ 数据整理
                │ 查下级街道/镇/乡 → 取中心
                │ 缺的 8 个单元用地理编码补中心
                │ build_asset2_v2.py：名称整理
                ▼
┌────────────────────────────────┐
│ asset2_admin_geo.csv           │
│ 1,094 行 / 40 区县             │
│ 1,086 个街道/镇/乡 + 8 个补点  │
│ B 复用 A（同 SHA）             │
└────────────────────────────────┘
```

```text
坐标 POI 线

┌──────────────────────────────────────────────────────────┐
│ 输入数据                                                  │
│ A 物业处: 地址（SQL）                                     │
│ A 房交: 面坐标多边形（CSV）                               │
│ B 征收处 / 奥格: 地址（xlsx）                             │
└───────────────────────────┬──────────────────────────────┘
                            │ 地址转坐标（geocode）
                            │ 面坐标转成高德 GCJ-02（wgs2gcj）
                            │ 房交侧坐标反查行政区划（regeo）
                            ├─────────────────┐
                            │                 ▼
                            │   ┌──────────────────────────┐
                            │   │ 源数据：房交 3,260 行     │
                            │   │ CSV 无街道列；有面坐标    │
                            │   └─────────────┬────────────┘
                            │                 │ 面坐标顶点均值
                            │                 │ → wgs2gcj → regeo
                            │                 ▼
                            │   ┌──────────────────────────┐
                            │   │ 改后的数据：房交 3,260 行 │
                            │   │ 补出乡镇街道 / 高德区县   │
                            │   │ adcode / 规范地址         │
                            │   │ 坐标不动（0.0 m）         │
                            │   │ 覆盖 3,260/3,260          │
                            │   │ → 写回 asset1 房交行      │
                            │   └──────────────────────────┘
                            ▼
┌──────────────────────────────────────────────────────────┐
│ 原始响应 / 工作缓存                                       │
│ 数据/任务A外源数据/raw_cache.zip                          │
│ 数据/任务A外源数据/regeo_fangjiao.jsonl（3,373）          │
│ 数据/任务B外源数据/raw_cache_b.zip                        │
│ .audit_work/b_poi_work/geocode_b.jsonl                    │
└───────────────────────────┬──────────────────────────────┘
                            │ 判断坐标是否可信
                            │ 同一地址只查一次，再把结果分给两侧记录
                            ▼
┌──────────────────────────────────────────────────────────┐
│ 生成文件                                                  │
│ 数据/任务A外源数据/asset1_poi_coord.csv（12,042）         │
│ 数据/任务B外源数据/asset1_poi_coord.csv（56,202）         │
│ review_needed.csv（待复核清单）                           │
│ manifest.json（资产指纹）                                 │
│ A: 可信 9,451（可算距离）                                 │
│ B: 严格可信 41,416；放宽后 50,026                         │
│ B: 坐标由地址算出；遮地址时连坐标一起遮                   │
└──────────────────────────────────────────────────────────┘
```

#### 2.2.2 任务A数据


| 项目（任务 A · 注入前） | 数量 | 示例 |
|---|---:|---|
| 数据量 | 物业处 8,782 条；房交 3,260 条；合计 12,042 条 | query{village_id=1680855546638295042、village_name=龙景天都、area_name=武隆区、street_name=凤山街道} …(共 20 列，省略 16 列)…；candidate{愉悦安=3556656f402e943645de829cc3fe6b17、小区名=龙景天都、区县=武隆区、地址=建设中路109号} …(共 14 列，省略 10 列)… |
| 标签状态 | 2,709 个 complete_positive_set；6,073 个 unknown | complete：query{village_id=1680855546638295042、village_name=龙景天都、area_name=武隆区、street_name=凤山街道} …(共 20 列，省略 16 列)…；unknown：query{village_id=1704668331566403585、village_name=国航小区、area_name=江北区、street_name=观音桥街道} …(共 20 列，省略 16 列)… |
| 金标准 | 2,709 对（全部为原始标注；不依赖外源补全） | mapping{sql_village_id=1680855546638295042、csv_yuyue_id=3556656f402e943645de829cc3fe6b17、match_type=精确匹配、source=原始标注、confidence=human、distance_m=空} …(共 13 列，省略 7 列)… |
| 名称一致性 | 2,709 / 2,709 = 100.0%；名称变体 0 条 | query{village_id=1680855546638295042、village_name=龙景天都、area_name=武隆区} …(共 20 列，省略 17 列)…；candidate{愉悦安=3556656f402e943645de829cc3fe6b17、小区名=龙景天都、区县=武隆区} …(共 14 列，省略 11 列)… |

| 项目（任务 A · 注入后） | 数量 | 示例 |
|---|---:|---|
| 数据量（不变） | 物业处 8,782 条；房交 3,260 条；合计 12,042 条 | query{village_id=1680855546638295042、village_name=龙景天都、area_name=武隆区、street_name=凤山街道} …(共 20 列，省略 16 列)…；candidate{愉悦安=3556656f402e943645de829cc3fe6b17、小区名=龙景天都、区县=武隆区、地址=建设中路109号} …(共 14 列，省略 10 列)… |
| 标签状态 | 2,883 个 complete_positive_set；5,899 个 unknown（其中坐标不可用 216、近处待核验 215、同名未配对 156） | complete：query{village_id=1680855546638295042、village_name=龙景天都、area_name=武隆区、street_name=凤山街道} …(共 20 列，省略 16 列)…；unknown：query{village_id=1704668331566403585、village_name=国航小区、area_name=江北区、street_name=观音桥街道} …(共 20 列，省略 16 列)… |
| 金标准 | 3,037 对（2,709 原始标注 + 317 外源补全 + 11 人工复核补录） | mapping{sql_village_id=1680855546638295042、csv_yuyue_id=3556656f402e943645de829cc3fe6b17、match_type=精确匹配、source=原始标注、confidence=human、distance_m=空} …(共 13 列，省略 7 列)…；另一条：mapping{sql_village_id=1680855546638295042、csv_yuyue_id=72fb5d015b2cd8492ca8d9c7918e45ea、match_type=同名+坐标重合、source=外源坐标补全、confidence=high、distance_m=36.5} …(共 13 列，省略 7 列)… |
| 名称一致性 | 3,022 / 3,037 = 99.5%；名称变体 15 条（0.5%） | query{village_id=1913116619834302465、village_name=荣泰苑、area_name=开州区} …(共 20 列，省略 17 列)…；candidate{愉悦安=634dd45dc0cc996ef24ea40e5695ecc5、小区名=泰苑、区县=开州区、地址=开州区云枫街道睡佛路131号} …(共 14 列，省略 10 列)… |
| 坐标可信 / 可用 | asset1 可信 9,451 / 12,042；正例 2,147 个 pair 有可用坐标、890 个无坐标 | 可信：asset1{表=物业处、记录ID=1704428247587983362、名称=山水家园、区县=江北区、level=住宅区、经度=106.487122、纬度=29.565839、可信=True} …(共 20 列，省略 12 列)…；不可信：asset1{表=物业处、记录ID=1704679178720219137、名称=六福苑、区县=江北区、level=兴趣点、高德区县=沙坪坝区、不可信原因=区县不符(高德=沙坪坝区)} …(共 20 列，省略 13 列)… |
| 行政中心解析 | query 8,780 / 8,782；candidate 3,260 / 3,260；4 个 pair 未解析 | asset2{区县=武隆区、行政区划=凤山街道、级别=street、中心经度=107.664086、中心纬度=29.346845} …(共 13 列，省略 8 列)… |
| 外源地理 POI | 12,042 行（物业处 8,782 + 房交 3,260；可信 9,451） | asset1{表=物业处、记录ID=1704428247587983362、名称=山水家园、区县=江北区、level=住宅区、经度=106.487122、纬度=29.565839、可信=True} …(共 20 列，省略 12 列)… |
| 行政地理 | 1,094 行（40 个区县；1,086 个街道 + 8 个兜底单元） | asset2{区县=万州区、区县adcode=500101、行政区划=牌楼街道、级别=street、中心经度=108.375202、中心纬度=30.797249} …(共 13 列，省略 7 列)… |
| 评估划分 | 实体簇 2,015 / 432 / 432；pair 2,114 / 452 / 471 | split_entities{entity_type=query、entity_id=1680855546638295042、component_id=component-000002、split=test、seed=13}（5 列全列） |
| 成对资产 | 8,454 / 1,788 / 1,873（负例 3 倍） | pairs_train{query_id=1704428247587983362、candidate_id=923e91e031e69f5087135c88bd651ac7、label=0、split=train、match_type=full_hard_negative} …(共 23 列，省略 18 列)… |
| 外源调用 | geocode 14,985；regeo 3,373；district 57；raw 15,920 条唯一响应 | geocode{query=重庆市江北区大石坝街道山水家园、location=106.487122,29.565839、level=住宅区} …(响应字段省略)…；regeo{location=106.569350,29.639287、district=两江新区、township=金山街道} …(响应字段省略)… |

注：2026-12-22 对 rho=0 的 Full Model 错误做了人工复核，把 11 个真实匹配补入 mapping（3,026→3,037 对；其中多为一个小区对应多个地块）。随后已解冻并按新 mapping 重建 split manifest（split-v2）；查询侧 train/validation/test 划分保持不变，11 个新候选实体进入 test（test 候选 460→471），test gold 由 460 对增至 471 对。后续所有 rho 指标均按新 gold 重算。

#### 2.2.3 任务B数据
| 项目（任务 B · 注入前） | 数量 | 示例 |
|---|---:|---|
| 数据量 | 征收处 28,101 条；奥格 28,101 条；合并表 28,101 行（两侧合计 56,202 条侧记录） | merged{征收处_填报编码=2700000002、征收处_房屋所属区县=城口县、征收处_房屋所属街道=巴山镇、征收处_房屋地址=巴山镇仁河路42号；id=1.867476050057937e+18、fwssqx=城口县、fwssjd=巴山镇、fwxxdz=巴山镇仁河路42号} …(共 152 列，省略 144 列)… |
| 原始表 / 合并 | 征收处 28,103 + 奥格 79,886 → 合并 28,101 对；2 条征收处未入表（旧版方案记录：1 条无法匹配、1 条奥格侧废弃） | merged{征收处_填报编码=2700000002、id=1.867476050057937e+18} …(共 152 列，省略 150 列)… |
| 标签状态 | 28,101 个 complete_positive_set；0 个 unknown / confirmed_empty；2 条未入表 | merged{征收处_填报编码=2700000002、征收处_房屋所属区县=城口县、征收处_房屋所属街道=巴山镇、征收处_房屋地址=巴山镇仁河路42号} …(共 152 列，省略 148 列)… |
| 金标准 | 28,101 对（1:1 全覆盖，注入前后不变） | merged{征收处_填报编码=2700000002、id=1.867476050057937e+18} …(共 152 列，省略 150 列)… |
| 同址重复 | 393 组 / 1,347 行；最大 30 行 | merged{征收处_填报编码=1300000315、id=1.874703702460305e+18、征收处_房屋地址=福山路650号} …(共 152 列，省略 149 列)… |
| 共享普查编号 | 8,563 行（30.5%）双侧普查编号相同 | b_census{I=500229000166687、EE=500229000166687、C=1.867476050057937e+18、ED=2700000002}（4 列全列） |
| 结构字段同值率 | 管理单位 / 层数 / 所属单位 100%；建成年份 100%（28,070 非空）；用途 97.30%；业务状态 99.99% | merged{征收处_管理单位=冉维勤、征收处_层数=3、征收处_建成年份=2011、征收处_房屋用途=居住；gldw=冉维勤、cs=3、jcnf=2011、fwyt=居住} …(共 152 列，省略 144 列)… |
| 评估划分 | 19,720 / 4,206 / 4,175 | split_manifest{query_id=2700000002、split=train} …(split manifest 其余字段省略)… |
| ID 质量 | 征收处 1 个重复编码（800001135）；奥格 5 组重复 ID 已修复（10 行）；奥格 ID 16 位有效数字 | B_id_repair{Excel 行号=977、原始ID=1.868921880275108e+18、修复ID=900000000000001}、B_id_repair{Excel 行号=978、原始ID=1.868921880275108e+18、修复ID=900000000000002}（3 列全列）；merged{征收处_填报编码=800001135} …(共 152 列，省略 151 列)… |

| 项目（任务 B · 注入后） | 数量 | 示例 |
|---|---:|---|
| 数据量 / 金标准（不变） | 征收处 28,101 条 + 奥格 28,101 条；金标准 28,101 对 | merged{征收处_填报编码=2700000002、id=1.867476050057937e+18} …(共 152 列，省略 150 列)… |
| 坐标可信 / 可用 | 严格 41,416 / 56,202（73.7%）；扩展 50,026（89.0%）；16 无坐标、96 区县错配、2 越界 | 可信：asset1{表=征收处、记录ID=2700000002、名称=巴山镇仁河路42号、区县=城口县、街道或地址=巴山镇、level=门址、经度=108.472679、纬度=32.112310、可信=True} …(共 22 列，省略 13 列)…；不可信：asset1{表=征收处、记录ID=2700000004、名称=巴山镇人民路56号、区县=城口县、level=乡镇、高德区县=城口县、不可信原因=untrusted_level(乡镇)} …(共 22 列，省略 15 列)… |
| 外源地理 POI | 56,202 行（征收处 28,101 + 奥格 28,101；可信 41,416；可信_扩展 50,026） | asset1{表=征收处、记录ID=2700000002、名称=巴山镇仁河路42号、区县=城口县、街道或地址=巴山镇、level=门址、经度=108.472679、纬度=32.112310、可信=True} …(共 22 列，省略 13 列)… |
| 行政地理 | 1,094 行（与任务 A 同一份区划表，逐字节相同） | asset2{区县=万州区、区县adcode=500101、行政区划=牌楼街道、级别=street、中心经度=108.375202、中心纬度=30.797249} …(共 13 列，省略 7 列)… |
| 行政组合 | 992 个 (区县, 街道)；992 / 992 可匹配 | asset2{区县=城口县、区县adcode=500229、行政区划=巴山镇、级别=street、中心经度=108.447264、中心纬度=32.110223} …(共 13 列，省略 7 列)… |
| 外源调用 | 27,120 个唯一地址；27,198 次查询；24 次引擎错误；0 次逆地理编码 | asset1{表=征收处、记录ID=2700000002、名称=巴山镇仁河路42号、区县=城口县、街道或地址=巴山镇、level=门址、经度=108.472679、纬度=32.112310、可信=True} …(共 22 列，省略 13 列)… |



### 2.3 数据划分

#### 2.3.1 外源资产审计与冻结

```text
py code/audit_geo_assets.py --output-dir code/geo_assets
```

这条命令读取两张外源全量长表，并只生成一个 `code/geo_assets/geo_manifest.json` 审计报告，包含后续流程会用到的SHA-256指纹(用来锁定数据文件的，只要改动，后续流程会报警)。


#### 2.3.2 并查集区分实体并划分数据集

```text
py code/build_entity_splits.py \
  --output-dir code/split_manifest_full \
  --version split-v2
```
以任务A为例，
这条命令只有一个输入文件：邻接表`数据/A_mission_匹配映射_v2.csv`（3,037 行，SHA-256 `9d8130ccd1ec9ac9869bd474f73698f4e872b545502c2170a00d5042c55e95a7`），实际读取的字段只有 `sql_village_id` 和 `csv_yuyue_id` 两列 ID。**本命令不读任务 B**，映射路径由 `er/config.py` 的 `MAPPING_PATH` 固定。当前 split manifest 已按 2026-12-22 的新 mapping 重建为 `split-v2`；重建后查询侧 train/validation/test 划分不变，新增 11 个候选实体落入 test，候选 test 460→471。

**第 1 步** · 读边。 从邻接表 数据/A_mission_匹配映射_v2.csv 取两列 ID，得到 3,037 条 (小区ID, 房源ID)。

**第 2 步** · 并查集建实体。 由于源表格是多对多的，所以使用并查集算法，把每个物理实体分到一组，放在split_entities.csv 文件内（实际上第3步和第2步在代码里面是同时做的），里面内容如下。
```text
entity_type,entity_id,component_id,split,seed
query,1674362158372081665,component-000001,train,13
query,1680855546638295042,component-000002,test,13
query,1681204215828897794,component-000003,train,13
```
逐行解读
```text
query                           ← 被分类为 query 记录（只有query或candidate两类）
1680855546638295042             ← 它自己在源文件中的 ID
component-000002                ← 它被分到了 2 号物理实体
test                            ← 2 号组整体被分到 test数据集（划分为train validation test） 
13                              ← 这套划分是 seed=13 产生的
```

| 一组物理实体内构成 | 物理实体数  | 含义 |
|---|---|---|
| 1 query + 1 candidate | 2,750 | 普通一对一 gold |
| 1 query + 2 candidates | 109 | 一个小区对上两个房源 |
| 1 query + 3 candidates | 8 | 同上 |
| 1 query + 4 candidates | 6 | 同上 |
| 1 query + 5 candidates | 1 | 同上 |
| 1 query + 8 candidates | 1 | 补录后最多的一个（泽胜温泉城） |
| 2 queries + 1 candidate | 4 | 两个小区同时主张同一个房源 |

**第 3 步** · 划分train/validation/test数据集
使用哈希排序（实际上就是一次随机）后，将数据集train validation test的物理实体各自划分为 2,015 / 432 / 432 即 70.0% / 15.0% / 15.0%，放在split_entities.csv 文件内。如果是"pair 单位"，train/validation/test 现在是 2,114 / 452 / 471；如果写"候选库单位"，是 2,111 / 451 / 471。2026-12-22 人工复核补录 11 对后，已用新 mapping 重建 split-v2；查询侧划分不变，新增候选实体进入 test。

问：为什么必须整簇分，不能按 pair 随机分？
答：看那 4 个 2 queries + 1 candidate 的簇——同一个房源被两个小区都标成了 gold。如果按 pair 随机切，完全可能出现：query A 和这个房源在 train（模型见到这条正例），query B 和同一个房源在 test（模型又被要求再判一次）。模型等于背过了这个房源的名字和坐标，test 指标虚高，而且这种泄漏从结果上看不出来。

主结果报告两种协议：**跨记录归纳**（测试记录 ID 未在训练出现，但同一物理地点可能有另一条记录）与**跨地点归纳**（测试物理地点实体簇完全不出现在训练；论文主协议）。随机 pair 划分只作附录诊断；整体名称覆盖多个期次时，项目级名称与其期次实体进入同一实体簇；B 侧地址重复且确认属同一建筑物的记录共享 `entity_cluster_id`，原记录保留、不删行。使用 5 个固定 seed，方法之间配对复用 split、候选池、负例和 mask。

#### 2.3.3 构造 train/validation/test 的负例并向量化

```text
py code/build_pair_features.py \
  --output-dir code/training_assets_full_v5 \
  --split-manifest code/split_manifest_full/split_manifest.json \
  --candidate-source full \
  --negative-ratio 3 \
  --split-seed 13
```
输入任务A的3个文件和外源的2个文件的excel表格，3个文件所属的任务A的mapping 里只有正例（3,037 条），一条负例标签都没有，所以需要构造。

构造负例，以 query_id=1852284257089507329 为例，它在 mapping 里只有一行（配 da915017… 明月小区）。要造 3 条负例（`--negative-ratio 3`设置的数量）：
**1.** 把同训练集(split) 的所有元素都当候选池：这个 query 在 train训练集中，train训练集有 2015个物理实体簇(共 2,111 个 candidate)；
**2.** 扣掉同物理实体簇的金标准gold：把这 1 条 gold（da915017… 明月小区）从池子里剔除 → 剩 2,110个candidate,共2014个物理实体；
**3.** 计算 16 维向量：放入 `pairs_train.csv`中

| # | 特征 | 怎么算 | 备注 |
|---|---|---|---|
| 1 | name_exact | 归一化名字相等且非空 → 1 | 会被 rho 遮蔽 |
| 2 | name_similarity | 归一化名字的字符二元组 Jaccard | 会被 rho 遮蔽 |
| 3 | address_similarity | 同样的 Jaccard，作用在地址上 | query 地址恒空 → 恒 0；无合法对称替代 |
| 4 | area_match | 区县字符串相等（应走别名/代管等价） |  |
| 5 | street_match | 行政街道/镇/乡一致（去后缀，不按文本相似度） | candidate 侧已由逆地理编码补全 |
| 6 | coords_available | 距离算得出来 → 1 |  |
| 7 | coords_trust_both | 两侧坐标都可信 → 1 |  |
| 8 | poi_distance_m | 距离（米）除以 2000，上限 10 | 158.1 m → 0.0791 |
| 9–12 | poi_distance_lt_100m / 100_300m / 300_1000m / gt_1000m | 距离分档 one-hot |  |
| 13 | poi_district_match | 高德区县相等 |  |
| 14 | type_match | 物业类型相等 |  |
| 15 | admin_center_distance_m | 两侧行政中心球面距离（米）除以 2000，上限 10 | 未解析记 -1；只在两侧解析成功时可用 |
| 16 | admin_center_same | 两侧解析到同一行政单元 → 1 | 单元 = 等价区县类 + 规范化行政原名 |

**B 任务旧 22 维：6 个结构字段（17–22；legacy）**

旧 B 22 维在这 16 维基础上再追加 6 个源表结构字段的匹配特征；这 6 维是旧 B schema 独有，A 没有对应源字段。当前 44 维主模型改用 DeepSeek B 的 34 个内部特征（包含更丰富的结构字段）+ 10 个外源特征，见 §6.1：

| # | 特征 | B 源字段（征收处 / 奥格） | 怎么算 | 备注 |
|---|---|---|---|---|
| 17 | year_match | 建成年份 `EL` / `R` | 两侧字段都非空且完全相等 → 1 | 当前为字符串精确匹配 |
| 18 | floors_match | 层数 `EK` / `Q` | 同上 | 当前为字符串精确匹配 |
| 19 | manager_match | 管理单位 `EJ` / `O` | 同上 | 组织名未做后缀归一化 |
| 20 | builder_match | 建设单位 `EI` / `M` | 同上 | 缺失时记 0 |
| 21 | owner_match | 所属单位 `ER` / `BC` | 同上 | 组织名未做后缀归一化 |
| 22 | status_match | 业务状态 `EC` / `DF` | 同上 | 类别精确匹配 |

旧 22 维实现是去掉首尾空格后的精确相等（`int(bool(left and right and left == right))`），没有做年份/层数的数值归一化，也没有做组织名相似度或“有限公司/有限责任公司”后缀归一化；因此 `"2000"` 与 `"2000.0"` 在旧实现中会判 0。B 的 28,101 条同行 gold 上，这 6 个字段在非空值上基本逐字相等；这是旧 22 维 schema 的行为。当前 44 维主模型的结构组按 DeepSeek B 特征实现，E4a 的定义也相应改为 DS 结构组（11 个特征），不能再套用旧的 6 个 `*_match`。

**4.** 按三个维度组合候选：先按 POI 距离升序（query 坐标周围 9 个网格、最近 30 个），再按名字相似度name_similarity降序，最后同区县兜底；三段是按优先级首尾相接的一条队列，先来的先筛掉，后来的不用；POI 距离近的行够多时，文本和区县通道对结果没有任何贡献。
**5.** 取前 3 条（3 × gold 数 = 3 × 1 = 3），写成 3 行 label=0、provenance=constructed_negative、match_type=full_hard_negative。

最后如果这个源query是train的，就都放入 `pairs_train.csv`。如果是另外两个数据集就放入对应的文件。结果就是 pairs_train.csv 里这 4 行：

| candidate_id | label | 候选名 | 候选区县 | poi_distance_m |...|
|---|---|---|---|---|---|
| da915017…f835 | 1 | 明月小区 | 垫江县 | 158.11 | ...|
| 252bfe53…1765 | 0 | 丽水南岸 | 垫江县 | 184.40 |... |
| 0931ed39…ae25 | 0 | 翠湖名都 | 垫江县 | 194.20 | ...|
| 4cafda4a…ffd45 | 0 | 滨湖郡 | 垫江县 | 265.19 | ...|

### 2.4 最终数据集

两个任务的最终资产均为「7 个元数据列 + 特征向量」的成对表加一份不存向量的 manifest；划分单位是实体（A 为物理实体簇，B 为同行 + 同址簇），同一实体只落入一个 split。

任务 A（`code/training_assets_full_v5/`）：

| 项目（任务 A · 最终数据集） | 规模 | 说明 |
|---|---:|---|
| 训练集 `pairs_train.csv` | 8,454 行 | 正例 2,114 + 负例 6,340；实体簇 2,015；训练与早停 |
| 验证集 `pairs_validation.csv` | 1,788 行 | 正例 452 + 负例 1,336；实体簇 432；选阈值 |
| 测试集 `pairs_test.csv` | 1,873 行 | 正例 471 + 负例 1,402；实体簇 432；只汇报 |
| **合计** | **12,115 行** | 正例 3,037 + 负例 9,078；正例合计等于 §2.2.2 的金标准 3,037 |
| 特征维度 | 16 维 | 源表 10 个维度 + 6 个计算维度（计算维度：`poi_distance_m`、`poi_distance_lt_100m`、`poi_distance_100_300m`、`poi_distance_300_1000m`、`poi_distance_gt_1000m`、`admin_center_distance_m`） |
| 文件列数 | 23 列 | 7 个元数据列（`query_id` / `candidate_id` / `label` / `split` / `provenance` / `match_type` / `confidence`）+ 16 维特征 |
| `feature_manifest.json` | — | 只记 23 列字段白名单、输入与资产及三份 pairs 的 SHA-256、负例政策、`split_seed=13`、`negative_ratio=3`；不存向量 |

任务 B（`code/b_assets_v1/`）：

| 项目（任务 B · 最终数据集） | 规模 | 说明 |
|---|---:|---|
| 训练集 `pairs_train.csv` | 78,880 行 | 正例 19,720 + 负例 59,160；同址簇 19,003；训练与早停 |
| 验证集 `pairs_validation.csv` | 16,824 行 | 正例 4,206 + 负例 12,618；同址簇 4,072；选阈值 |
| 测试集 `pairs_test.csv` | 16,700 行 | 正例 4,175 + 负例 12,525；同址簇 4,072；只汇报 |
| **合计** | **112,404 行** | 正例 28,101 + 负例 84,303；正例合计等于 §2.2.3 的金标准 28,101 |
| 特征维度 | 22 维（legacy；当前主模型 44 维见 §6.1） | 旧 22 维：源表 16 个维度 + 6 个计算维度；44 维主模型另见 §6.1 |
| 文件列数 | 29 列（legacy） | 7 个元数据列 + 旧 22 维特征 |
| `feature_manifest.json` | — | 只记旧 29 列字段白名单、工作簿与 POI 资产及三份 pairs 的 SHA-256、负例政策、`split_seed=13`、`negative_ratio=3`；不存向量 |

两套资产口径：负例按 `--negative-ratio 3`（3 × gold 数）构造并按 query 去重；A 的个别 query 因同 split 候选池不足略少于 3 倍（训练 6,340 / 6,342、验证 1,336 / 1,356、测试 1,402 / 1,413），B 恰为 1:3（59,160 / 12,618 / 12,525 均为正例的 3 倍）。特征向量没有单独文件，就是三份 CSV 的后 16 / 22 列；两份 `feature_manifest.json` 只记列白名单、指纹和负例政策，不存向量。三份 pairs 与 manifest 是 §4.1–§4.2 / §6.6 旧 A/B 实验的输入；一旦重建即视为新数据版本，必须重新记录指纹。B 当前主模型的 44 维特征不是这里的 22 列 CSV，而是 `.audit_work/llm_exp/full_model_ext_b/features/` 中的独立矩阵。

> **B 特征 schema 版本说明（2026-12-28）**：当前主表 Full Model 已升级为 **44 维 = DeepSeek B 的 34 个内部源表特征 + 10 个外源特征**。上面的 `code/b_assets_v1/` 22 维 CSV、`configs/task_b.yaml` 的 `base22` 和旧消融都是 legacy 对照，不再作为主结果；44 维特征矩阵、消融与主结果位于 `.audit_work/llm_exp/full_model_ext_b/`，复现方法见 §6.6 和 `llm_work/FULL_MODEL_B_FEATURE_EXPANSION.md`。

## 3 通用适配器

> 本节及以下 YAML/代码说明主要描述 **旧 22 维** B 工作流（`base22`）；当前 44 维主模型由 `.audit_work/llm_exp/full_model_expanded_b.py` 等实验脚本运行，旧配置仍可复现 legacy 结果，但不能替代 44 维主结果。详见 §6.6 与 `llm_work/FULL_MODEL_B_FEATURE_EXPANSION.md`。

A/B 的代码边界按“数据制备 → 方法”切开：

- **划分之前（数据制备）允许不同**：数据源、记录视图、金标准、候选池、负例采样、split 单位、B 的 6 个结构字段、POI 来源。这些由 `er/tasks.py` 的任务适配器和 `configs/*.yaml` 的 `data` / `assets` 段表达，不是方法差异。新增任务只需要新增 adapter 和 YAML。
- **划分之后（pairs_train/validation/test 与 feature_manifest 冻结起）必须相同**：`er/features.py` 编码 → `er/runner.py` 训练/打分 → `er/eval.py` 阈值与集合指标。A/B 没有 `if task ==` 分支，差异只剩 YAML 参数和输入文件。

| 项 | 任务 A | 任务 B | 载体 |
|---|---|---|---|
| 入口 | `run_pipeline.py --config configs/task_a.yaml` | `--config configs/task_b.yaml` | 同一脚本 |
| 特征编码 | `er/features.py`：`pair_features` / `encode_row` / `encode_pair` | 同左 | 同一实现 |
| schema | 16 维 | 旧 22 维（16 + 6 结构）；主模型 44 维见 §6.1 | 旧 `features.schema`；44 维为扩展实验 |
| 候选池模式 | full | district | `candidates.mode` |
| 遮蔽 | 小区名两列置零 | 房屋地址文本置空（同名两列） | `masking` + 数据 |
| 模型 | 规则 + Full/E1/E2（E3 复用规则行） | 旧配置：规则 + Full+structure/E1/E2/E3/E4a；44维主模型消融见 §6.3 | `models`（旧配置） |
| 基线 | FS/BM25F/BGE | 同三个 | `baselines` |
| 阈值/指标 | 20,000 桶直方图、micro/macro、覆盖率、正例命中率 | 同左 | `er/eval.py` |
| 评估元数据 | query_state / label_caveat / candidate_pool | 不同取值 | `evaluation` |
| 输出 | `code/full_library_results_disk_v6/` | `code/b_results_v2/`、`code/b_baseline_results/` | `output` |

### 3.1 YAML 如何驱动一次运行

`run_pipeline.py` 只做四件事：读 YAML、构造 `TaskData`、按 `--stages` 调度、合并结果。`er.pipeline_config.load_config` 的处理顺序是：

1. 读 `configs/*.yaml`，与 `DEFAULT_CONFIG` 深度合并，YAML 只写与默认值不同的项；
2. 相对路径统一按仓库根目录解析，`data.source` 中的每个文件转成绝对路径；
3. 校验 `task`、`features.schema`（旧配置支持 base16/base22）、`masking.fields ⊆ schema`、`models` 非空；`groups: all` 展开后与 schema 取交集（A 的 Full Model 因此不会包含 structure 组）；当前 B 44 维主模型由扩展实验脚本运行，不属于这个旧 schema 配置；
4. 应用命令行覆盖（`--ratios`、`--models`、`--methods`、`--output-dir`、`--seed`），再由 `--stages` 决定执行哪些阶段。

| YAML 段 | 读取方 | 作用 |
|---|---|---|
| `task` / `data` | `pipeline_config` + `tasks.load_task` | 选 adapter、源文件、split manifest/seed、字段映射 |
| `assets` | `assets.build_assets` | `--stages assets` 重建 split/pairs：split 比例、seeds、负例倍率、candidate_source |
| `features` | `tasks.py` + `runner.py` | 旧配置 `schema` 决定 16/22 维；结构字段固定为 6 个 `*_match`，`structure_source` 仅作来源记录；B 44 维主模型由扩展实验脚本构造 |
| `candidates.mode` | `tasks.py` + `runner.pool_indices` | full / district，决定每个 query 的候选下标 |
| `masking` | `runner.mask_rows` + `eval.mask_flags` | 遮蔽字段、seed、rho 列表 |
| `models` | `runner._train_model` | 每个配置的特征组；`rule: exact` 只取 name_exact |
| `lightgbm` | `runner._train_model` | 超参、轮数、早停、线程数 |
| `evaluation` | `runner` + `eval.aggregate_predictions` | 直方图桶数、query_state、label_caveat、candidate_pool 列、候选数口径 |
| `baselines` | `runner.run_baselines` | 方法清单、归一化方式 |
| `scoring` | 预留 | 当前统一内存矩阵；`cache_dir` / `batch_size` 暂未参与计算 |
| `output` | `run_pipeline` / `runner` | 结果目录、comparison/manifest 文件名、query-set 命名、merge 输出 |

从 A 切到旧 22 维 B 时，方法链上最关键的两个键如下（`models` 另多一个 E4a / Full+structure 配置，`evaluation` 提供评估元数据；44 维新主模型见 §6.1 与 §6.6）：

```yaml
features:   {schema: base22}          # 追加固定的 6 个结构字段
candidates: {mode: district}           # 全库 -> 区县阻断
```

`masking.fields` 在 A/B 完全一样（都是 `name_exact`/`name_similarity` 两列），差别只是 B 的 `name` 本身就是房屋地址；`task` / `data` / `evaluation` / `output` 分别负责 adapter、评估元数据和产物路径。

### 3.2 适配器如何接入

`er/tasks.py` 的契约是 `TaskData`，它只承载“输入”和“候选池”：

| 字段 / 方法 | 含义 |
|---|---|
| `queries` / `candidates` | 标准化后的记录（`name`/`area`/`street`/`address`/`type`/坐标/POI/行政中心等） |
| `gold` | `query_id -> {candidate_id}`；A 来自 mapping，B 来自同行 1:1 |
| `validation_ids` / `test_ids` | 由 split manifest 与 gold 过滤后的评估 query |
| `schema` / `mask_fields` / `candidate_mode` | 从旧 YAML 落到 16/22 维、遮蔽列、full/district；B 44 维主模型不经过该旧 schema |
| `block_indices` | district 模式下每个 query 的候选下标；full 模式为 `None` |
| `views()` | 预归一化的 `RecordView` 缓存，供 `encode_pair` 使用 |
| `pool_indices()` / `pool_candidates()` / `pool_size()` | runner 取候选的唯一入口 |

`load_task(cfg)` 按 `data.adapter` 分派：

- `task_a`：SQL/CSV → `standardize_*` + `attach_geo` → mapping gold → split manifest → 全库池；
- `task_b`：xlsx → `build_records` → 同行 gold → split manifest → 区县块 `block_indices`。

适配器**不实现**特征、模型、阈值和指标——这些在 `er/features.py` / `er/runner.py` / `er/eval.py`，所有任务共用。新增任务 C 的完整配置见 §3.3。

### 3.3 新增任务 C：要配置什么
在适配之前，必须先有这份“划分好的向量数据集”。YAML 和适配器只是“描述它、读它”。

#### 3.3.1 `configs/task_c.yaml` 

```yaml
task: C

data:
  adapter: task_c
  assets_dir: code/c_assets_v1
  split_manifest: code/c_assets_v1/split_manifest.json
  split_seed: 13
  source:
    records: 数据/C_源表.xlsx
    mapping: 数据/C_金标准.csv
    poi: 数据/任务C外源数据/asset1_poi_coord.csv
    admin: 数据/任务C外源数据/asset2_admin_geo.csv

assets:
  split_seeds: [13]
  split_ratios: [0.7, 0.15, 0.15]
  negative_ratio: 3
  candidate_source: full

features:
  schema: base16
  structure_source: []

candidates:
  mode: full

masking:
  fields: [name_exact, name_similarity]
  seed: 42
  ratios: [0.0, 0.3, 0.6, 1.0]

models:
  - {name: Full Model, groups: all}
  - {name: 主字段精确匹配, rule: exact, groups: [text]}
  - {name: E1 remove admin center, groups: [text, admin, type, poi]}
  - {name: E2 remove POI, groups: [text, admin, type, admin_center]}

lightgbm:
  learning_rate: 0.04
  num_leaves: 31
  min_child_samples: 20
  feature_fraction: 0.9
  bagging_fraction: 0.9
  bagging_freq: 1
  num_boost_round: 300
  early_stopping: 30
  num_threads: 1

evaluation:
  histogram_bins: 20000
  query_state: complete_positive_set_from_gold_row
  label_caveat: non-gold candidates in the same pool are treated as negatives
  candidate_pool: full_library
  candidate_count: constant

baselines:
  methods: [fs, bm25f, bge]
  normalization: minmax
  model_type: baseline

output:
  dir: code/c_results_v1
  baseline_dir: code/c_baseline_results
  comparison: full_candidate_comparison.csv
  manifest: manifest.json
  query_sets: dir
  query_set_pattern: rho_{rho}_{method}.csv
  merged: code/c_results_v1/full_candidate_comparison_all.csv
```

配置约束：

- `masking.fields` 必须是 `features.schema` 的子集；
- `models[].groups` 只能引用 schema 里的组，`groups: all` 自动展开；
- `candidates.mode: full` 不需要 `block_indices`，`district` 必须由 adapter 提供；
- `evaluation.candidate_count`：全库用 `constant`，区县块用 `mean`；
- `output.merged` 只有 A 需要；B/C 若用专用报表，留空并由自己的 merge 脚本生成。

#### 3.3.2 适配器 `er/tasks.py::load_task_c`

返回 `TaskData`，只做四件事：

| 要做 | 对 C 的要求 |
|---|---|
| 读记录 | 从 `cfg["data"]["source"]` 读 C 的源表，统一成 `id` / `name` / `address` / `area` / `street` / `type` + 坐标、POI、行政中心字段；可用 `er/records.py` 补全 |
| 金标准 | 构造 `gold: qid -> {cid}`；1:1、mapping、多对多都可以，runner 只消费集合 |
| split | 读 `cfg["data"]["split_manifest"]`，取 `split_seed` 对应的 query/candidate split；`validation_ids` / `test_ids` 由 gold 过滤 |
| 候选池 | full 模式返回 `None`；district 模式构造 `block_indices: qid -> [候选全局下标]` |

```python
def load_task_c(cfg) -> TaskData:
    source = cfg["data"]["source"]
    queries, candidates = read_and_standardize_c(source["records"])
    gold = read_gold(source["mapping"])
    split = read_split_manifest(cfg["data"]["split_manifest"], cfg["data"]["split_seed"])
    validation_ids = [qid for qid in split["validation"] if qid in gold]
    test_ids = [qid for qid in split["test"] if qid in gold]
    return TaskData(
        task_id="C",
        queries=queries,
        candidates=candidates,
        gold=gold,
        validation_ids=validation_ids,
        test_ids=test_ids,
        query_splits=split["query_splits"],
        schema=SCHEMA_16,  # 或 SCHEMA_22 / SCHEMA_C
        mask_fields=tuple(cfg["masking"]["fields"]),
        candidate_mode=cfg["candidates"]["mode"],
        block_indices=build_blocks_c(queries, candidates) if cfg["candidates"]["mode"] == "district" else None,
        stats={...},
    )
```

注册两行：

```python
# er/tasks.py
if adapter == "task_c":
    return load_task_c(cfg)

# er/pipeline_config.py
if cfg["task"] not in {"A", "B", "C"}:
    raise ValueError(f"unsupported task: {cfg['task']!r}")
```

适配器不写特征、模型、阈值、指标；这些全部复用。

#### 3.3.3 按需扩展（只有 C 与 A/B 不同时才做）

| 情况 | 要改的文件 | 说明 |
|---|---|---|
| C 复用 16/22 维字段 | 无 | `features.schema: base16/base22` 直接可用 |
| C 有新的源表字段 | `er/features.py` + `er/pipeline_config.py` | 新增 `SCHEMA_C`、`FIELD_GROUP`、`encode_row` 映射；schema 白名单加 `baseC` |
| C 需要自己的 split/pairs | `er/assets.py` | 加 `build_task_c_assets(cfg)` 分支；或在外部生成后把 `data.assets_dir` 指过去 |
| C 需要自己的报表 | 新脚本或 `merge_comparisons` | 方法链之外，不影响实验结果 |

`pairs_*` 的列契约不变：7 个元数据列 + schema 的特征列；同时要有 `feature_manifest.json`。

#### 3.3.4 运行与验收

```text
py code/run_pipeline.py --config configs/task_c.yaml --stages assets
py code/run_pipeline.py --config configs/task_c.yaml --stages main
py code/run_pipeline.py --config configs/task_c.yaml --stages baselines
py code/run_pipeline.py --config configs/task_c.yaml --stages merge
```

验收四项：

1. `load_config` 通过（schema、masking、models 校验）；
2. `--stages main` 打印 `validation=(N, d) test=(M, d)`，d 与 schema 一致；
3. 用第一个 rho 的阈值和 query set 与手算/旧实现对照；
4. 在 `code/tests/test_pipeline.py` 加一条 config 加载与编码器等价测试。

`run_pipeline.py` / `er/runner.py` / `er/eval.py` 不需要改。

### 3.4 划分后的不变量

- 输入契约是 `pairs_train/validation/test.csv` + `feature_manifest.json`（7 个元数据列 + 16/22 个特征列）；
- `er/runner.py` 只通过 `TaskData` 的 `queries` / `candidates` / `gold` / `validation_ids` / `test_ids` / `pool_indices` / `views` 取数据，不读任务名，也没有 `if task == "A/B"`；
- 因此划分后新增任务不需要改 `runner.py` / `eval.py`；只改 `data` 段、adapter，以及 adapter 注册和 `task` 校验各一行。只有 C 引入新特征字段时才改 `features.py` 增加 schema（特征定义属于输入契约）。


## 4 方法方案

任务 A/B 共用同一套代码：`er/runner.py` 负责编码、训练、阈值与集合聚合，`er/tasks.py` 只负责输入适配（记录、gold、split、候选池）。全部参数收敛到 `configs/task_a.yaml`、`configs/task_b.yaml` 的 `task` / `data` / `assets` / `features` / `candidates` / `masking` / `models` / `lightgbm` / `evaluation` / `baselines` / `scoring` / `output` 段；运行只切换配置文件和 `--stages assets|main|baselines|merge`，旧入口脚本保留为薄包装。`assets` 段显式控制 split 比例、seed、负例倍率等资产重建参数，`--stages assets` 为显式重建（不包含在 `all` 里）。

### 4.1 命令一：四档遮蔽跑主实验及阈值选择

```text
py code/run_pipeline.py --config configs/task_a.yaml --stages main
```

任务 A 的全部参数都在 `configs/task_a.yaml`：数据源与字段映射、`split_manifest`/`split_seed`、特征 schema、候选池模式、遮蔽比例与 seed、5 个模型配置、LightGBM 参数、阈值分桶和输出目录。命令行只保留 `--models`、`--ratios`、`--seed` 等临时覆盖项；旧的 `--data-dir`、`--mask-ratios` 入口仍可用（`run_full_library_experiment.py` 已是薄包装）。

用 pairs_train.csv 训练、用 pairs_validation.csv 定阈值，然后让 432 个物理实体的 test query 各自对全部 3,260 个候选打分，按阈值切成预测集合，最后算指标；rho = 0 / 0.3 / 0.6 / 1.0 四档 × 4 个配置，共 16 次独立运行。

**1.** 四挡遮蔽：实体级别的遮蔽，只要这个 query 或者 candidate 被遮蔽了，就固定隐去这一行 16 维向量中的 name_exact 和 name_similarity 列。四挡指 rho 为四个数值时，按各自的概率隐去各自数量的行的这两列。`pairs_train.csv` 永远是未遮蔽版本，遮蔽只发生在实验运行时的内存里。为什么要这样做，是为了模拟真实跨源数据里“名称不可用/不完整”的情况，并量化模型在名称缺失时还能靠什么匹配。因为现实里面，名称有可能是完全对应的，也可能是不完整的，这样比较符合真实业务场景。

**2.** 用遮蔽后的训练集训练：输入 16 维数值特征（定义见 §2.3.3），本命令运行 4 个配置：

| # | 配置 | 类型 | 用到的特征 |
|---|---|---|---|
| 1 | 主字段精确匹配 | 规则 | 只取 name_exact（0/1）当分数 |
| 2 | **Full Model** | 学习 | 文本 + POI + 行政一致性 + 两维行政中心 |
| 3 | E1 remove admin center | 学习 | Full Model 去掉两维行政中心 |
| 4 | E2 remove POI | 学习 | Full Model 去掉整个 POI 组（坐标可用/可信、距离/分档、高德区县匹配），保留行政中心 |

三个外部基线（Fellegi-Sunter、BM25F、BGE-M3）由命令二单独运行，使用同一批候选、同一 split、同一遮蔽标记和同一 validation 阈值选择。

**3.** validation 定阈值：阈值计算方式详情见后续阈值选择于工作点章节。validation定阈值 被用了两次（早停监控 + 选阈值），因此阈值指标存在轻微乐观偏差，应说明这是 validation-tuned 而非 test-tuned。

**4.** test 预测打分：用 validation 阈值切 test 候选集合并计算指标，test 不参与调参。

**5.** 命令一产生的正式结果文件如何被使用

```text
code/full_library_results_disk_v6/
  full_candidate_comparison.csv
  full_candidate_manifest.json
  rho_0_*_query_sets.csv
  rho_0.3_*_query_sets.csv
  rho_0.6_*_query_sets.csv
  rho_1_*_query_sets.csv
```

`full_candidate_comparison.csv` 用于主对比和消融表；`rho_0.6_Full_Model_query_sets.csv` 这类文件用于逐 query 错误分析；`full_candidate_manifest.json` 用于核对 query 数、candidate 数、rho、seed、split seed、POI 哈希和 `data_fingerprint`。这里的四档完整库结果是 `fixed_pool` 排序诊断，候选池固定为全量 3,260 条，因此不能代替名称遮蔽后重新生成名称召回索引的 `end_to_end` 候选召回实验。`unknown` query 仍不等于 `confirmed_empty`，所以这些文件也不能单独证明严格业务拒识率。

### 4.2 命令二：运行外部基线

```text
py code/run_pipeline.py --config configs/task_a.yaml --stages baselines
```

三个基线的方法清单、归一化方式和输出目录同样在 `configs/task_a.yaml` 的 `baselines` 段；`--stages all` 会依次跑主实验、基线和合并。
三个基线与 §4.1 共用同一候选库、split、遮蔽比例和 validation 阈值（20,000 桶），差别只在输入表示、模型与是否使用外源地理证据；BGE-M3 不训练、只对遮蔽文本重新编码。

| 方法 | 输入表示 | 模型 / 打分 | 训练 | POI / 行政证据 | 遮蔽处理 |
|---|---|---|---|---|---|
| **§4.1 Full Model** | 16 维数值特征（文本 / POI / 行政 / 行政中心） | LightGBM 概率 | 每个 rho 重训 | 用：POI 距离、分档、高德区县、行政中心 | 置零 `name_exact`、`name_similarity` 两列 |
| Fellegi-Sunter | 名称/地址（字符二元组相似度分级）、区县、街道、类型 | 比较字段概率 → 对数似然比 | 训练集估匹配/非匹配概率 | 不用 | 与其余基线一致：只把 `name` 比较级记 `masked`，地址/区县/街道/类型按自然缺失处理 |
| BM25F | 名称/地址/街道/区县/类型（独立字段） | 字段倒排 + 字符二元组词项 → 加权 BM25 分数 | 建索引，不训练 | 不用 | 名称字段置空，其余字段保留 |
| BGE-M3 | 名称/地址/区县/街道/类型序列化文本 | `BAAI/bge-m3` 稠密向量 → cosine | 不训练，只编码 | 不用 | 名称字段置空后重编码，其余字段保留 |



> **注意：** Fellegi-Sunter 与其他基线现在都只遮名称比较级：实体被遮蔽时 `name` 记 `masked`，地址、区县、街道、类型仍按各自是否有值计算。这样 FS 在 rho>0 与其余基线使用同一遮蔽口径。

## 5 任务A实验：完整候选库集合评估

### 5.1 设置

以下结果来自 A 任务完整候选库穷举评估，覆盖每个测试 query 的全部 3,260 个房交候选。测试集为 432 个已映射正例 query，共 1,408,320 个 query-candidate pair；另外 5,899 个未映射 query 保持 `unknown` 并排除。映射完整性假设下，未列入现有 mapping 的候选暂按负例计，因此这些指标是条件性评估，不能当作已独立确认的负例结论。

- 训练资产：`code/training_assets_full_v5`
- 完整候选库结果：`code/full_library_results_disk_v6/full_candidate_comparison_all.csv`
- 外部基线结果：`code/baseline_results_full/baseline_comparison.csv`
- 名称遮蔽比例：`rho ∈ {0, 0.3, 0.6, 1.0}`；实体级确定性遮蔽，seed=42
- split：gold 图连通分量划分，seed=13；validation 433 个正例 query，test 432 个正例 query
- 各模型阈值仅依据 validation 完整候选集选择
- **主模型**：Full Model = LightGBM + 文本/结构特征 + POI + 两维行政中心特征
- **外部基线**：规范化主字段精确匹配、Fellegi-Sunter、BM25F、BGE-M3；它们只使用名称/地址/区县/街道/类型字段，**不使用 POI 外部资产**。Full Model 的优势因此包含外部地理证据，正文按此口径解释
- **消融**：E1（去掉两维行政中心）、E2（去掉 POI、保留行政中心）、E3（去掉 LightGBM，改用 name_exact 规则）

主对比的五条方法分别代表不同的匹配范式，选择逻辑如下：

| 方法 | 范式 | 回答的问题 | 为什么选它 |
|---|---|---|---|
| **主字段精确匹配** | 规则 / 下界 | 只靠名称完全相等，能做到多少？ | 最朴素的对照；学习模型如果连它都超不过，说明方法没有价值 |
| **Fellegi-Sunter** | 经典概率记录 linkage | 比较字段概率 + 似然比，能不能解决？ | ER 领域最经典、可解释的强基线；rho=0 时 96.60，说明名称可用时任务接近饱和 |
| **BM25F** | 词法检索 | 字段加权的字符/词项匹配够不够？ | 代表非神经的词法路线；能暴露名称前缀、同街候选共享 bigram 的弱点 |
| **BGE-M3** | 稠密语义向量 | 语义 embedding + cosine 能不能补足名称缺失？ | 代表“不训练、只编码”的语义路线；rho>0 快速退化，说明通用语义向量不等于实体解析 |
| **Full Model** | 结构化数值特征 + GBDT | 把 POI、行政、类型、距离分档等数值证据交给树模型，能否在名称缺失时保持？ | 本文方法；与上面四条形成“规则 → 概率 → 词法 → 稠密 → 结构化”的完整谱系 |

这五条覆盖了规则、概率、词法、稠密、结构化数值五种归纳偏置；同一候选池、同一 split、同一遮蔽标记和同一 validation 阈值保证它们可比。baseline 都是 text-only（不使用 POI 外部资产），Full Model 使用 POI/行政证据，因此差距中包含“证据访问差异”，不能全部归因于模型结构。

名称遮蔽作用于训练、validation 和 test 的名称成对特征。该实验仍是 `fixed_pool` 排序/集合输出评估，不等于名称遮蔽后同步重新生成名称召回索引的 `end_to_end` 实验。`rho=1.0` 的精确匹配基线会对每个候选给出相同的零分，validation 分数只有一个桶，阈值取 `+inf`、test 输出空集（recall 0），不能把这种退化解读为区分能力。

### 5.2 主对比（全候选集合评估）

本节是**正式的全候选库实体解析主对比**：5 个方法（4 个独立基线 + Full Model）对每个测试 query 逐一评分全部 3,260 个候选，再按 validation 阈值输出候选集合。负例是该 query 的完整候选库中未被 gold mapping 标注的 candidate；评估的是“一个 query 最终返回哪些 candidate”的集合质量。

每格为 **pair-level（micro）** Precision / Recall / F1（%），不是 query-level 指标。

| 方法 | rho=0 P/R/F1 | rho=0.3 P/R/F1 | rho=0.6 P/R/F1 | rho=1.0 P/R/F1 |
|---|---:|---:|---:|---:|
| **Full Model** | 96.88 / 98.94 / 97.90 | 96.30 / 66.24 / 78.49 | 97.73 / 45.65 / 62.23 | 98.10 / 32.91 / 49.28 |
| 主字段精确匹配 | 93.59 / 99.15 / 96.29 | 91.50 / 47.98 / 62.95 | 89.02 / 15.50 / 26.40 | 0.00 / 0.00 / 0.00 |
| Fellegi-Sunter | 96.88 / 98.73 / 97.79 | 95.74 / 47.77 / 63.74 | 71.55 / 17.62 / 28.28 | 4.14 / 88.96 / 7.92 |
| BM25F | 92.16 / 94.90 / 93.51 | 91.14 / 45.86 / 61.02 | 41.74 / 21.44 / 28.33 | 9.13 / 38.22 / 14.74 |
| BGE-M3 | 88.03 / 96.82 / 92.21 | 79.05 / 42.46 / 55.25 | 32.00 / 16.99 / 22.19 | 6.24 / 38.43 / 10.74 |

rho=0 时最强基线为 Fellegi-Sunter（F1 97.79），Full Model 为 97.90；rho=0.3 时最强基线为 Fellegi-Sunter（F1 63.74），Full Model 为 78.49；rho=0.6 时最强基线为 BM25F（F1 28.33），Full Model 为 62.23；rho=1.0 时最强基线为 BM25F（F1 14.74），Full Model 为 49.28。

需要说明：`rho=1.0` 时名称列全部为 0，规则基线的 validation 分数只有一个桶，阈值取 `+inf`，test 输出空集（recall 0、F1 0）；Fellegi-Sunter 仍能依靠区县/街道/类型等非名称字段工作（P 4.14、R 88.96、F1 7.92）。该档比较以 F1 为准。

任务A 的 LLM 短名单条件基准已并入第 7 章开头的 **表 7.1-1**（第二块）；该块采用 Full Model top-100 短名单、100 validation 选阈值，不能与本表全库主对比逐项比较。完整协议与限制见表 7.1-1 下方。

### 5.3 消融

消融只改变 Full Model 的单一组件或打分器；E3 直接把 LightGBM 换成 `name_exact` 规则，复用主对比的规则结果，不重复计数。覆盖率 = 有非空预测的 test query 比例；正例命中率 = 至少返回一个正确候选的正例 query 比例；两者都越高越好。

> **为什么消融表不用 P/R 作主指标**：P/R 处于不同工作点，不能横向比较；P 可被“少答”刷高（如 E2 在 rho=0.6：P 52.80、R 18.05、覆盖率 19.44%），R 可被“全答”刷高（如 E2 在 rho=1.0：R 94.27、覆盖率 99.77%、F1 7.56%）。F1 是阈值选择准则，覆盖率回答“是否作答”，命中率回答“作答是否正确”。新的三个指标更合理。

**表 5.3 消融（每格：F1 / 覆盖率 / 正例命中率，%）**

| 消融设置 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| **Full Model** | 97.90 / 99.07 / 99.07 | 78.49 / 68.98 / 68.52 | 62.23 / 48.38 / 47.69 | 49.28 / 35.42 / 34.95 |
| E1 remove admin center | 97.41 / 100.00 / 100.00 | 78.34 / 68.75 / 68.29 | 63.71 / 50.00 / 49.07 | 48.80 / 34.95 / 34.49 |
| E2 remove POI | 97.90 / 99.07 / 99.07 | 63.74 / 49.54 / 49.31 | 26.90 / 19.44 / 18.52 | 7.56 / 99.77 / 94.44 |
| E3 去 LightGBM（主字段精确匹配） | 96.29 / 99.07 / 99.07 | 62.95 / 49.77 / 49.31 | 26.40 / 16.90 / 15.74 | 0.00 / 0.00 / 0.00 |

- **POI 是名称缺失条件下的主要增量**：与 E2（去掉 POI、保留行政中心）相比，Full Model 在 rho=0.3 / 0.6 / 1.0 的 F1 高 14.75 / 35.33 / 41.72 个百分点；覆盖率同时从 68.98% / 48.38% / 35.42% 变为 49.54% / 19.44% / 99.77%。rho=0 时两者 F1 持平（97.90），说明名称可用时 POI 不提供额外信息；rho=1.0 时 E2 的 99.77% 覆盖率是“几乎全答”的退化，F1 只有 7.56%，不能当作更好。
- **行政中心特征没有稳定增量**：E1 与 Full Model 的 F1 差在四个 rho 上均不超过 1.48 个百分点，方向随 rho 变化（rho=0.6 时 Full Model 反而低 1.48 个百分点）；覆盖率也基本同量级（rho=0.6 时 E1 50.00% vs Full 48.38%）。行政中心与 `street_match`/`area_match` 高度共线，这是可解释的负结果。
- **去掉 LightGBM 后规则明显退化**：E3 直接用 `name_exact` 规则替代学习模型，F1 相对 Full Model 在 rho=0 / 0.3 / 0.6 / 1.0 下降 **1.61 / 15.54 / 35.83 / 49.28** 个百分点；覆盖率从 99.07% / 68.98% / 48.38% / 35.42% 变为 99.07% / 49.77% / 16.90% / 0%。名称完整时规则已接近 Full（96.29 vs 97.90），名称缺失后规则无法利用 POI/行政证据，说明 LightGBM 的价值主要是把非名称证据组合进排序。
- rho=1 时所有模型都失去名称；E2 还额外失去 POI，只剩在区县池内高度同质的行政/类型/行政中心特征，排序能力大幅下降。validation 最大 F1 的切点因此下移，变成几乎全答；大量负例 candidate pair 被纳入预测集合，precision 崩塌，F1 反而下降。覆盖率和命中率只是“答得多”的机械结果，不代表区分能力变强。




### 5.4 阈值选择与工作点

阈值是什么？模型输出的是概率，而不是true false，需要一个分界点把连续分数切成“预测为正/负”。把 validation 完整候选集的分数放进 20,000 个桶，第一个桶装下0 ~ 1/20000之间的分数，第二个桶装下0.00005 ~ 0.00010之间的分数，累计正负例数量，从高到低计算每个切点的F1值，选 F1 最大的切点作为 τ；test 上 score ≥ τ 判正、score < τ 判负。

> **单桶 / 全答退化：** 如果 validation 的所有分数落在同一个桶（例如 rho=1.0 且名称列全 0 的规则基线），或者最大 F1 切点把 validation 的全部候选都收进来（“全答”最优），都视为没有可区分的工作点，阈值取 `+inf`，test 输出空集（recall 0、F1 0），而不是用“全答”制造 recall=1 的假象。

**各 rho 的选定阈值与工作点（Full Model）**

| rho | 选定 tau | validation F1 | test Precision | test Recall | test F1 | 覆盖率 | 正例误拒率（越低越好） |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.786 | 98.47 | 96.88 | 98.94 | 97.90 | 99.1% | 0.9% |
| 0.3 | 0.902 | 78.80 | 96.30 | 66.24 | 78.49 | 69.0% | 31.0% |
| 0.6 | 0.910 | 59.70 | 97.73 | 45.65 | 62.23 | 48.4% | 51.6% |
| 1.0 | 0.929 | 47.91 | 98.10 | 32.91 | 49.28 | 35.4% | 64.6% |

**rho=0.6 的阈值明细**

| tau | validation F1 | test Precision | test Recall | test F1 | 覆盖率 |
|---:|---:|---:|---:|---:|---:|
| 0.7 | 16.61 | 9.61 | 75.80 | 17.06 | 91.4% |
| 0.8 | 39.75 | 34.78 | 54.35 | 42.42 | 67.8% |
| 0.85 | 36.97 | 36.04 | 49.89 | 41.85 | 63.9% |
| 0.88 | 38.40 | 41.26 | 48.62 | 44.64 | 56.2% |
| 0.9 | 38.12 | 41.56 | 48.62 | 44.81 | 56.2% |
| 0.905 | 37.62 | 41.35 | 48.20 | 44.51 | 56.0% |
| 0.908 | 35.56 | 40.56 | 46.50 | 43.32 | 54.4% |
| 0.91（验证集选定） | 59.70 | 97.73 | 45.65 | 62.23 | 48.4% |
| 0.912 | 58.19 | 97.66 | 44.37 | 61.02 | 47.2% |
| 0.92 | 58.19 | 97.66 | 44.37 | 61.02 | 47.2% |
| 0.95 | 57.81 | 97.94 | 40.34 | 57.14 | 42.8% |

上图的tau就是桶的分界点，可以看到阈值并不是乱定的，当遮蔽率固定的时候，桶的F1值最大，那这个桶的分界点就作为阈值，可以看到，它的F1相关指标也是最好的，说明是合理选的，不是乱选。

需要如实说明的阈值行为：在 rho=0.6 时，`[0.90, 0.91)` 区间集中了 331 个候选且以假阳性为主，阈值从 0.908 提高到 0.910 时 Precision 从 41.26% 跳到 97.73%、覆盖率从 56.2% 降到 48.4%。这一定位为**工作点敏感**，不是模型能力结论：当前全局单一阈值偏保守，高遮蔽档下约一半正例 query 输出空集。覆盖率与正例误拒率因此作为限制报告，不放进优势结论。

### 5.5 输出核验与限制

已核对：28 个 comparison 组合（4 个 rho × 7 个唯一配置：5 个主对比 + 2 个额外消融；E3 复用主对比的规则行，不新增唯一配置）；每个 query-set 文件均有 432 个唯一 query；各行 `prediction_count` / `gold_count` 与 JSON ID 列表长度一致；每个 rho 的 pair 混淆矩阵总数均为 432 × 3,260；预测列表无重复，且预测与 gold candidate ID 均属于标准化后的 3,260 条候选记录。

- `unknown` query 未作为负例，且本轮没有独立确认的 `confirmed_empty`，因此不报告严格拒识率或业务特异度。
- 非 mapping 候选按负例计仅在当前 mapping 完整的假设下成立。2026-12-22 已对 rho=0 的 Full Model 错误做人工复核：11 个真实匹配补入 gold（其中多为一个小区对应多个地块），16 个 `query_coords_trust=False` 的 query 问题行（15 FP + 1 FN）先剔除，剩余 4 个名称变体 FN 已确认是模型漏召回；其他 rho 和基线未逐条人工复核。补录后 test gold 由 460 对增至 471 对，§5.2–§7.4 的 rho 指标均已按新 gold 重算。表 7.1-1 的 LLM 直接打分、Code-AutoML 与 Ditto+GEO 行使用既有预测集合按新 gold 重新评分，没有重新调用 API，也没有重新训练这些模型。
- `rho=0` 指不遮蔽名称；其余 rho 在训练、validation 和 test 数据中按实体哈希规则遮蔽。
- 固定候选库实验未改变候选召回，所以不能替代 `end_to_end` 名称遮蔽召回实验。
- A 查询侧没有独立地址字段；Full Model 与 E1 的差异只来自两维行政中心特征。
- 主对比中的外部基线不使用 POI 外部资产，这是 Full Model 的优势来源之一，不能把基线落后全部归因于模型结构；表 7.1-1 中的 Ditto + GEO 重训版使用该资产。

## 6 任务B实验：主对比与消融

### 6.1 设置

任务 B 复用任务 A 的六步流程、LightGBM 参数、validation 直方图阈值和集合指标，但主模型特征由原 22 维升级为 **44 维**，按 B 的数据形态做三处适配：

1. **候选池改为区县阻断**：每个 test query 只对同区县的奥格记录打分，平均 1,134 条/query。B 的金标准是 28,101 行 1:1 配对，两侧区县 100% 同值，因此区县阻断的候选召回率按构造为 100%。以下指标是“区内候选池”条件指标，不是 28,101 × 28,101 全库指标。
2. **B 没有独立小区名**：`name` 取完整房屋地址；原 22 维统一视图曾把 `address` 留空且 `address_similarity` 恒 0。新的 44 维主模型直接使用 B 两侧源表的地址列（`征收处_房屋地址` / `fwxxdz`），但按输入协议在 name 被遮蔽时把地址特征同步置零；因此这个升级没有绕过名称遮蔽。
3. **主表 Full Model 使用 44 维**：DeepSeek B 的 34 个内部源表特征 + Full Model 原有的 10 个外源特征；外部十维仍保留，旧 22 维和 GPT-25 扩展实验不再作为主表主模型。A 仍是 16 维（源表 10 + 计算 6）；A/B 主模型的特征口径不同，这是 B 主协议的一部分。

数据与划分：28,101 条 gold；同址簇 27,147 个（393 组同址记录整簇切，防止同址跨 split 泄漏）；train / validation / test = 19,720 / 4,206 / 4,175；成对资产 78,880 / 16,824 / 16,700。rho ∈ {0, 0.3, 0.6, 1.0}，实体级 seed=42，split seed=13；阈值只由 validation 的 20,000 桶直方图确定，test 只汇报。评估为 4,175 个 test query × 平均 1,134 个候选，pair-level micro P / R / F1。

### 6.2 主对比

每格为 pair-level（micro）Precision / Recall / F1（%）。

| 方法 | rho=0 P/R/F1 | rho=0.3 P/R/F1 | rho=0.6 P/R/F1 | rho=1.0 P/R/F1 |
|---|---:|---:|---:|---:|
| **Full Model（44维，DeepSeek-34内部+10外源）** | 99.40 / 100.00 / **99.70** | 89.82 / 86.01 / **87.87** | 83.90 / 77.87 / **80.77** | 63.88 / 94.61 / **76.27** |
| 主字段精确匹配 | 83.04 / 100.00 / 90.73 | 83.07 / 48.29 / 61.07 | 81.62 / 15.64 / 26.25 | 0.00 / 0.00 / 0.00 |
| Fellegi-Sunter | 84.19 / 97.68 / 90.43 | 83.99 / 47.23 / 60.46 | 81.62 / 15.64 / 26.25 | 0.92 / 97.68 / 1.83 |
| BM25F | 17.42 / 54.28 / 26.38 | 18.04 / 30.13 / 22.57 | 17.83 / 13.37 / 15.28 | 2.87 / 0.77 / 1.21 |
| BGE-M3 | 84.15 / 97.68 / 90.41 | 5.59 / 55.83 / 10.16 | 1.28 / 49.84 / 2.49 | 0.92 / 97.68 / 1.83 |

rho=1.0 时规则基线的名称列全为 0、validation 分数只有一个桶，阈值取 `+inf`，输出空集（F1 0）；Fellegi-Sunter 仍可依靠区县/街道/类型工作（P 0.92、R 97.68、F1 1.83）；该档比较以 F1 为准。BM25F / BGE-M3 只使用名称、地址、区县、街道、类型字段，不使用 POI 或结构特征。

### 6.3 消融

**表 6.3 消融（每格：F1 / 覆盖率 / 正例命中率，%）**

覆盖率 = 有非空预测的 test query 比例；正例命中率 = 至少返回一个正确候选的正例 query 比例；两者都越高越好。

| 消融设置 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| **Full Model（44维）** | 99.70 / 100.00 / 100.00 | 87.87 / 86.06 / 86.01 | 80.77 / 77.96 / 77.87 | 76.27 / 94.61 / 94.61 |
| E1 remove admin center | 99.70 / 100.00 / 100.00 | 87.89 / 86.08 / 86.04 | 80.83 / 78.08 / 77.99 | 76.29 / 94.63 / 94.63 |
| E2 remove POI | 99.69 / 99.98 / 99.98 | 82.07 / 97.27 / 97.27 | 72.81 / 94.13 / 94.13 | 69.90 / 93.29 / 93.29 |
| E3 去 LightGBM（主字段精确匹配） | 90.73 / 100.00 / 100.00 | 61.07 / 49.99 / 48.29 | 26.25 / 17.29 / 15.64 | 0.00 / 0.00 / 0.00 |
| E4a remove structure（DS结构组11维） | 99.22 / 99.43 / 99.43 | 76.79 / 88.55 / 88.53 | 63.15 / 81.77 / 81.77 | 59.50 / 78.01 / 78.01 |
| E5 remove all external（34内部） | 99.69 / 99.98 / 99.98 | 82.05 / 97.25 / 97.25 | 72.80 / 94.13 / 94.13 | 69.90 / 93.32 / 93.32 |


- **结构特征是 B 的主增量之一**：在 44 维新主模型上去掉 DS 结构组（建成年份/层数/管理单位/建设单位/所属单位/业务状态的 equality + ngram，共 11 个特征）后，F1 在 rho=0 / 0.3 / 0.6 / 1.0 分别下降 **0.48 / 11.08 / 17.62 / 16.77** 个百分点；rho=1.0 时覆盖率从 94.61% 降到 78.01%。rho=0.3/0.6 的覆盖率会因阈值移动而上升，不能把覆盖率变化直接当作特征收益；F1 同向下降更关键。
- **外源特征仍有贡献**：去掉 8 个 POI/坐标组特征后，rho=0.3/0.6/1.0 的 F1 下降约 **5.80 / 7.96 / 6.37** 个点；去掉 2 个行政中心特征几乎不影响结果；去掉全部外源（E5，34 维内部 LightGBM）后，F1 为 99.69 / 82.05 / 72.80 / 69.90。说明新版 44 维的增益主要由 B 内部结构字段构成，外源 POI 仍是高遮蔽下的补充信号。
- 其他同 §5.3



### 6.4 与任务 A 的差异

- A 的 rho=0 Full Model（16 维）为 97.90、最强基线 FS 为 97.79；B 的 44 维主模型为 99.70。A/B 的特征集、候选池和任务形态不同，不能把 99.70 与 97.90 的绝对差直接解释为“B 更容易”或“A 更难”。B 的最强非学习对照仍为精确匹配 90.73、FS 90.43、BGE 90.41；B 的自然条件仍受 393 组同址记录和完整地址前缀被同区候选共享的影响。
- B 的 BM25F / BGE-M3 明显弱于 A：B 的 `name` 是完整房屋地址，区县/街道前缀被同区同街候选共享，词法/稠密文本分数被前缀稀释；A 的 `name` 是小区名，区分度高。这是数据形态差异，不是实现差异。
- B 的候选池是区县阻断，A 是全库；B 的指标不能与 A 直接比较绝对高低，只能在同一协议内比较方法。

### 6.5 限制与口径

1. **候选池条件指标**：B 的每个 query 只对同区县候选打分，跨区县候选被阻断；金标准 100% 同区县，因此召回率按构造为 100%，但不能外推为 28,101² 全库结果。
2. **POI 是地址派生量**：B 的坐标来源、地址遮蔽下的泄漏边界与 E2 的解释见 §2.2.3；E2 的差异不能当作纯地理证据。
3. **BM25F / BGE 的弱表现是基线口径问题**：基线只使用文本字段，B 的完整地址前缀降低了文本区分度；若给基线使用去掉区县/街道前缀的地址后缀，结果会变强，但会偏离 A 的 `name=主字段` 口径。

### 6.6 复现命令与产物

```text
# 旧 22 维 legacy pipeline
py code/run_pipeline.py --config configs/task_b.yaml --stages assets
py code/run_pipeline.py --config configs/task_b.yaml --stages all
py code/merge_b_results.py

# 当前 44 维主模型（DeepSeek-34 内部 + 10 外源）
py .audit_work/llm_exp/full_model_expanded_b.py --skip-features --workers 1
py .audit_work/llm_exp/full_model_ext_b_ablation.py
```

任务 B 的旧数据源、区县阻断候选池、旧 22 维 schema、5 个旧模型配置、遮蔽比例、阈值和旧输出仍可在 `configs/task_b.yaml` 中复现；但当前主表 Full Model 已是 44 维，来自独立的特征扩展实验脚本，不能再由旧 `base22` 配置替代。44 维实验使用同一 split、参数、validation 阈值和 test 口径，特征与矩阵在 `.audit_work/llm_exp/full_model_ext_b/`。

产物：旧 22 维主表在 `code/b_results_v2/`；当前 44 维主表、消融和特征矩阵在 `.audit_work/llm_exp/full_model_ext_b/`（`comparison.json`、`ablation_comparison.json`、`features/`）；基线仍在 `code/b_baseline_results/`；B 的 POI 与行政区划资产在 `数据/任务B外源数据/`。完整说明见 `llm_work/FULL_MODEL_B_FEATURE_EXPANSION.md`。

## 7 深度学习模型、大模型与 Full Model 在任务A上的专项对比
### 7.1 实验结果
**表 7.1-1 任务A 的 Code-AutoML、LLM 直接打分与 Ditto+GEO 汇总（每格 P/R/F1，%）**

| 方法 | rho=0 P/R/F1| rho=0.3 P/R/F1| rho=0.6 P/R/F1| rho=1.0 P/R/F1|
|---|---:|---:|---:|---:|
| **开放工具协议 Code-AutoML** | | | | |
| Full Model（§5.2，旧特征协议对照） | 96.88 / 98.94 / **97.90** | 96.30 / 66.24 / **78.49** | 97.73 / 45.65 / **62.23** | 98.10 / 32.91 / **49.28** |
| GPT-6 Sol 写程序（新工具协议） | 93.96 / 99.15 / 96.49 | 89.68 / 47.98 / 62.52 | 89.02 / 15.50 / 26.40 | 0.96 / 94.69 / 1.91 |
| DeepSeek V4.1-Flash 写程序（新工具协议） | 93.60 / 99.36 / 96.40 | 92.59 / 47.77 / 63.03 | 97.26 / 15.07 / 26.10 | 13.00 / 8.28 / 10.12 |
| Qwen3.5-4B 写程序（新工具协议） | 失败 | 失败 | 失败 | 失败 |
| **LLM 直接打分（top-100 短名单；§5.2）** | | | | |
| Full Model（同短名单对照） | 95.34 / 100.00 / 97.62 | 96.25 / 65.39 / 77.88 | 97.49 / 41.19 / 57.91 | 未跑 |
| DeepSeek V4.1-Flash | 96.10 / 99.36 / 97.70 | 92.60 / 61.15 / 73.66 | 81.25 / 23.21 / 36.11* | 未跑 |
| GPT-6 Sol | 52.89 / 97.24 / 68.51 | 43.12 / 24.63 / 31.35 | 15.58 / 7.64 / 10.26 | 未跑 |
| Qwen3.5-2B（本地部署；100 val 子集） | 79.19 / 74.31 / 76.67 | 2.39 / 73.01 / 4.63 | 2.13 / 18.33 / 3.82 | 未跑 |
| **传统深度学习模型** | | | | |
| Ditto + GEO外源数据 | 96.86 / 98.30 / 97.58 | 56.62 / 46.28 / 50.93 | 89.21 / 45.65 / 60.39 | 89.04 / 41.40 / 56.52 |

**协议与限制（合并表）**

- **第一块（开放工具协议 Code-AutoML，§7.1）**：旧 Code-AutoML 行（rho=0 四行完全相同）已删除；Full Model 行按原值保留，标记为旧特征协议对照，不属于新工具协议生成结果。新程序由 GPT-6 Sol、DeepSeek V4.1-Flash、Qwen3.5-4B 在统一干净协议下生成：同一 A/B prompt、同一工具集合、系统 prompt 为空、`tool_choice=auto`、最多 16 轮工具调用、工具结果统一截断 6,500 chars、最多 10,000 output tokens、temperature 0；模型只通过 `llm_work.source_tools` / `protocol_tools` 获取数据，test gold 隐藏，不使用 Full Model 特征矩阵/缓存。任务A全库候选（每 query 3,260），4 档 rho，validation+test 全库重训/推理，阈值只用 validation，test 只汇报；每模型一次生成、一次训练/推理，未做 10 个训练种子平均。GPT-6 Sol 和 DeepSeek 的四个 rho 均有结果；Qwen3.5-4B 的程序运行时报 `too many values to unpack`，按失败处理，不将缺失值当作有效结果。`source_tools` 单页上限提高到 1,000,000 行，以支持生成程序按页读取 SQL/CSV。新 A 程序分别使用 9 个（GPT-6 Sol）和 33 个（DeepSeek）从允许源表可构造的特征，未获得 Full Model 的 10 个外源 POI/行政中心特征；A 的遮蔽后差距主要是特征访问差异，不是模型能力结论。LLM 直接打分和 Ditto+GEO 行仍是旧协议对照，不属于本次新 Code-AutoML 生成结果。
- **第二块（LLM 直接打分，§5.2）**：每个 query 先取 Full Model top-100 短名单，listwise K=100；validation 取 100 个随机 query 选阈值，test 为 432 个；只跑 rho=0/0.3/0.6，rho=1.0 未跑。短名单 gold 召回上限（test 432 / validation 100）：rho=0 为 100/100，rho=0.3 为 96.4/98.0，rho=0.6 为 94.6/97.0。带 `*` 的 DeepSeek rho=0.6 只完成 50/432 test（余额耗尽），不能当作完整 benchmark。
- **GPT-6 Sol 退化输出**：100 个候选同分的常数输出，test 为 7/432（rho=0）、80/432（rho=0.3）、77/432（rho=0.6）；validation 为 0/100、21/100、24/100。rho=0 的 validation F1=97.12 与 test F1=68.51 落差明显，稳定性不足，不建议作为正式结论。
- **Qwen3.5-2B 本地补充**：完整运行使用 433 validation + 432 test × 3 rho，共 2,595 次，实测累计 13.8 小时（平均 19.1 秒/次），无 API 费用。表中为与其他 LLM 行同协议采用 100 validation 子集选阈值（test F1 76.67 / 4.63 / 3.82）；改用全部 433 validation 时，test P/R/F1 为 79.10 / 74.73 / 76.86、2.39 / 70.06 / 4.62、2.23 / 52.02 / 4.28（rho=0/0.3/0.6）。Qwen 额外加了“概率最多两位小数”的格式约束；test 常数输出 47/432、158/432、222/432，validation 53/433、162/433、231/433；高遮蔽下 precision 仅约 2%，即使只看非常数 query，rho=0.3/0.6 的 F1 也只有 5.87/5.46。结论：Qwen3.5-2B 在名称遮蔽的 listwise 场景下不可用。
- **第三块（Ditto + GEO，外源证据；传统深度学习模型）**：这是判别式深度匹配模型（Chinese RoBERTa + GEO token），属于传统深度学习模型，与生成式 LLM 的直接打分不同，也不是 Code-AutoML；使用全库 3,260 候选、4 档 rho、test 432。它直接使用外源 POI/行政地理证据，因此单独列为一类；把它并在“LLM 直接打分”里会混淆生成式大模型与判别式深度模型的类别。

**表 7.1-2 任务B 的开放工具协议 Code-AutoML 与 Full Model 汇总（区县阻断全池；§7.1）（每格 P/R/F1，%）**

| 方法 | rho=0 P/R/F1| rho=0.3 P/R/F1| rho=0.6 P/R/F1| rho=1.0 P/R/F1|
|---|---:|---:|---:|---:|
| **开放工具协议 Code-AutoML（新生成程序；§7.1）** | | | | |
| Full Model（DeepSeek-34内部 + 10外源；44维；主模型） | 99.40 / 100.00 /**99.70** | 89.82 / 86.01 / **87.87** | 83.90 / 77.87 / **80.77** | 63.88 / 94.61 / **76.27** |
| GPT-6 Sol 写程序（新工具协议） | 96.81 / 99.62 / 98.19 | 94.07 / 65.01 / 76.88 | 89.68 / 43.07 / 58.19 | 87.83 / 32.31 / 47.24 |
| DeepSeek V4.1-Flash 写程序（新工具协议） | 99.26 / 99.43 / 99.34 | 76.49 / 75.52 / 76.00 | 59.72 / 60.34 / 60.03 | 54.44 / 53.13 / 53.78 |
| Qwen3.5-4B 写程序（新工具协议） | 失败 | 失败 | 失败 | 失败 |

表 7.1-2 的口径：任务B 的 4,175 个 test query、4,206 个 validation query，候选池为区县阻断（平均 1,134.08 候选/query），gold 为 1:1 同行配对；4 档 rho，阈值只用 B validation 选择。A 人工补录的 11 对只作用于 A；B 表使用 B 自己的 gold，未改。**B 的候选池和 gold 形态与 A 不同，表 7.1-2 不能与表 7.1-1 逐项做绝对数值比较。** Full Model 主模型现在是 **DeepSeek B 的 34 个内部源表特征 + Full Model 原有的 10 个外源特征，共 44 维**；它和旧 22 维、GPT-25+外源扩展实验使用同一 B 训练/validation/test、同一 LightGBM 参数与 validation 阈值协议，旧 22 维和 GPT-25 扩展不再列入主表。地址特征在 name 被遮蔽时同步置零，外源十维保持不变；没有使用 test 标签训练或选阈值。GPT-6 Sol 和 DeepSeek V4.1-Flash 的 Code-AutoML 行使用当前统一干净协议生成的新 B 程序；Qwen3.5-4B 的 B 程序运行时因 `数据/protocol_safe/B_query_records.csv` 相对路径不存在而报 `FileNotFoundError`，按失败处理。三者均未做 10 个训练种子平均。Code-AutoML 行分别使用 25 个（GPT-6 Sol）和 34 个（DeepSeek）B 内部特征，**没有使用任何外源 POI/行政中心特征**；与 44 维 Full Model 的特征集不同，不能把表中差异直接解释为模型能力结论。

### 7.2 扩展到大模型基线的成本与时间预算

**表 7.2-1 LLM 直接打分与写程序的费用/时间（人民币）**

| 方案 | 部署 | 直接打分：生产 A+B 费用（¥） | 直接打分：生产 A+B 耗时 |
|---|---|---|---|
| **LLM 直接打分（listwise，生产口径，K=100）** | | | |
| GPT-5（¥9/¥72） | API | ¥7,769 | ≈10 h |
| GPT-6 Astra（¥72/¥360） | API | ¥54,173 | ≈10 h |
| GPT-6 Sol（¥14.4/¥72） | API | ¥10,836 | ≈10 h |
| GPT-6 Luna（¥0.72/¥3.6） | API | **¥541.4** | ≈10 h |
| Claude Opus 5.5（¥28.8/¥144） | API | ¥21,672 | ≈10 h |
| Claude Sonnet 5.5（¥14.4/¥72） | API | ¥10,836 | ≈10 h |
| Claude Haiku 5.5（¥0.72/¥3.6） | API | **¥541.4** | ≈10 h |
| DeepSeek V4.1-Flash（谷时） | API | **¥770** | ≈10 h |
| Qwen3.5-9B IQ4_XS | 本地 4060 8GB | 不可行 | 不可行 |
| Qwen3.5-4B Q4_K_M | 本地 4060 8GB | ≈¥16–20（电费） | ≈300 h（实测 29.3 s/次） |
| **开放工具协议 Code-AutoML（本次实际生成）** | |**写程序：生成费用（¥）**|**写程序：生成时间**|
| GPT-6 Sol（A） | API | ¥0.94 | 123.27 s |
| GPT-6 Sol（B） | API | ¥1.10 | 128.77 s |
| DeepSeek V4.1-Flash（A） | API | ¥0.78 峰 / ¥0.39 谷 | 31.78 s |
| DeepSeek V4.1-Flash（B） | API | ¥1.13 峰 / ¥0.56 谷 | 29.88 s |
| Qwen3.5-4B（A） | 本地 | ¥0（API；电费未计） | 36.26 s |
| Qwen3.5-4B（B） | 本地 | ¥0（API；电费未计） | 89.11 s |

> 表 7.2-1 的单位统一为人民币（1 USD = 7.2 CNY），只列成本与时间，不含精度；直接打分块按生产口径（每个 query 用 Full Model top-100 短名单、listwise K=100；任务A 8,782 次、任务B 28,101 次、A+B 共 36,883 次），全库 benchmark 不在此表；写程序块为本次开放工具协议下实际发生的 A/B 代码生成记录。短名单在每个 rho 的遮蔽条件下由 Full Model 对 query 的全部候选打分、按概率降序取前 100，test 432 在 rho=0.3/0.6/1.0 的 gold 召回为 96.4%/94.6%/93.9%（K=50/200 为 94.4/90.6/89.2% 与 98.4/97.2/96.9%）；短名单指标条件于 top-100，不能与 §5 全库结果直接比较。API 按 2026-12 公开价（括号内为每百万 input/output tokens 人民币价）、本地按人民币电费（¥0.6/kWh、100 W、不含 GPU 折旧），耗时按 16 并发、15 s/次估算；模型可用性、温度、max_tokens、思考开关以运行日为准。

> 直接打分块：时间按 16 并发、15 s/次（listwise）估算；实际受 RPM 限制，Batch 约 24 h。本地 8GB 9B 因 1.54 万 tokens 超显存不可行；4B 已实测（A test 3 个 query、rho=0、K=100 短名单）：listwise prompt 约 11,500 tokens、输出约 1,500 tokens，稳态 29.2–29.3 s/次（首次 189.4 s，含 72.4 s 加载），100/100 个候选解析成功；按 36,883 次外推约 300 h（12.5 天）、电费约 ¥16–20（91–120 W）。2B 已做 3 档短名单 benchmark（2,595 次，平均 19.1 秒/次），但精度不可用；生产口径未测。

> 写程序块：均来自当前干净工具协议的最终成功生成记录，**不是预算值**。GPT-6 Sol、DeepSeek V4.1-Flash、Qwen3.5-4B 使用同一 A/B prompt、同一工具集合、无系统 prompt、`tool_choice=auto`、最多 16 轮工具调用、工具结果统一截断 6,500 chars、最多 10,000 output tokens、temperature 0；模型只通过工具读取数据，不能访问工作区或 test gold。表中 DeepSeek 费用按 API benchmark 的峰时/谷时价格计算，实际账单以账户为准；Qwen 为本地 4B，API 费用为 0，电费未计量。GPT-6 Sol 费用按输入 $2/M、输出 $10/M 计算。
>
> 首轮 6,000-token 预算的尝试也已实际发生：GPT-6 Sol 合计 248.61 s、$0.289972；DeepSeek 合计 36.17 s、峰时 $0.291234 / 谷时 $0.145618（两个任务都在 16 轮工具调用后仍未输出代码）；Qwen 合计 238.15 s、API 费用 0（A 生成、B 截断）。连同首轮尝试的累计值见 `llm_work/CODEGEN_RUN_REPORT.md`。Qwen3.5-4B 的程序在任务A evaluation 中运行时报 `too many values to unpack`，在任务B中报 `FileNotFoundError`，因此表 7.1-1 和表 7.1-2 的 Qwen 行均按失败处理。任务A validation+test 的实际评估耗时：GPT-6 Sol 388.5 s，DeepSeek V4.1-Flash 642.9 s。任务B validation+test 的实际评估耗时：GPT-6 Sol 12,160.5 s，DeepSeek V4.1-Flash 4,914.7 s；评估均为本地运行，无额外 API 费用。`source_tools` 单页上限最终提高到 1,000,000 行，以适配 GPT-6 Sol 任务B程序对 28,101 行侧表的单次读取。

### 7.3 LLM 直接打分的计算方法

§7.2 的 listwise 口径是：一个 query 的全部 K 个候选放进同一个 prompt，模型一次返回 K 个概率；之后按同一套 validation 阈值和集合指标。下面用任务 A 的一个真实 test query 走一遍。**模型返回的概率是示例值，不是实测结果**；query 与候选记录来自现有数据。为便于阅读，例子取 K=5；**正式协议是 K=100**（任务A全库 3,260、任务B区县阻断平均 1,134），K=100 时通用估算 prompt 约 15,400 tokens（Qwen3.5-4B 的 tokenizer 实测约 11.5k），计算方式与下面完全一样。

**（1）query 与 top-5 候选（示例用；正式 K=100）**

`query_id = 1680855546638295042`：名称 龙景天都，武隆区 / 凤山街道，地址空，用途 住宅（纯住宅）。top-5 候选（示例用；正式 K=100）取自 Full Model 在 rho=0 下的短名单（生成步骤见 §7.2）：

| # | candidate_id | 名称 | 区县 / 街道 | 地址 | POI 距离 | gold |
|---|---|---|---|---|---|---:|
| 1 | `72fb5d01…` | 龙景天都 | 武隆区 / 凤山街道 | 建设中路109号 | 36.7 m | 1 |
| 2 | `3556656f…` | 龙景天都 | 武隆区 / 凤山街道 | 建设中路109号 | 29.7 m | 1 |
| 3 | `d7dc814c…` | 盛景天下 | 渝北区 / 仙桃街道 | 渝北区兰馨大道12号 | 不可用 | 0 |
| 4 | `21b400de…` | 御景天水 | 九龙坡区 / 中梁山街道 | 冬山路7号 | 不可用 | 0 |
| 5 | `f0dd43e1…` | 北大资源燕南 | 九龙坡区 / 九龙街道 | 兴堰路3-11号 | 不可用 | 0 |

本 query 有 2 个 gold（c1、c2），不是 1:1；c3–c5 为负例。表中 candidate_id 为前 8 位，完整 ID 在 §2 的 mapping 与缓存中。

**（2）一次调用的输入（节选）**

```text
[system] 你是跨源物理地点实体解析的判定员……（5 条粒度规则 + JSON 输出要求，约 306 tokens）

[user]
记录 A（来源一）：
名称：龙景天都
区县：武隆区
街道：凤山街道
地址：无
用途：住宅（纯住宅）

候选记录（房交）：
[1] 名称：龙景天都；区县：武隆区；街道：凤山街道；地址：建设中路109号；用途：住宅
    证据：区县一致；街道一致；坐标可信；距离 36.7m；POI 区县一致；用途不一致；行政中心 0.0m；同单元
[2] 名称：龙景天都；区县：武隆区；街道：凤山街道；地址：建设中路109号；用途：住宅
    证据：区县一致；街道一致；坐标可信；距离 29.7m；POI 区县一致；用途不一致；行政中心 0.0m；同单元
[3] 名称：盛景天下；区县：渝北区；街道：仙桃街道；地址：渝北区兰馨大道12号；用途：住宅
    证据：区县不一致；街道不一致；坐标不可信；距离不可用；POI 区县不一致；用途不一致；行政中心 108817.9m；不同单元
[4] …（御景天水，同理；距离不可用）
[5] …（北大资源燕南，同理；距离不可用）

请对每个候选输出 match 和 probability，只输出 JSON：
{"results":[{"id":1,"match":1,"probability":0.97}, ...]}
```

实际 prompt 中 [2]~[5] 都有完整证据行，这里为排版省略 [4][5]。K=5 的 prompt 约 1,095 tokens（系统约 306 + 用户约 789）；K=100 约 15,400 tokens。

**（3）模型返回（示例）**

```json
{"results":[
  {"id":1,"match":1,"probability":0.98},
  {"id":2,"match":1,"probability":0.96},
  {"id":3,"match":0,"probability":0.02},
  {"id":4,"match":0,"probability":0.01},
  {"id":5,"match":0,"probability":0.00}
]}
```

**（4）阈值 → 预测集合 → 单 query 指标**

validation 上用 20,000 桶直方图选 τ；这里取 τ=0.50 便于演示。

| 输出 id | 候选 | probability | ≥ 0.50 | gold |
|---|---|---:|---|---:|
| 1 | c1 | 0.98 | 是 | 1 |
| 2 | c2 | 0.96 | 是 | 1 |
| 3 | c3 | 0.02 | 否 | 0 |
| 4 | c4 | 0.01 | 否 | 0 |
| 5 | c5 | 0.00 | 否 | 0 |

预测集合 `S(q) = {c1, c2}`，gold `G(q) = {c1, c2}`，所以 TP=2、FP=0、FN=0：

`P = TP/(TP+FP) = 1.0`，`R = TP/(TP+FN) = 1.0`，`F1 = 1.0`。

若 c2 的概率变成 0.42、c3 变成 0.55（其余不变），预测集合变成 `{c1, c3}`，则 TP=1、FP=1、FN=1：`P = R = F1 = 0.50`。阈值不变时，单个候选分数的变化会直接改变最终集合和指标。

**（5）汇总到最终指标**

432 个 test query 都跑完后，把所有 query 的 TP/FP/FN 相加（pair-level micro）：

`P = ΣTP/(ΣTP+ΣFP)`，`R = ΣTP/(ΣTP+ΣFN)`，`F1 = 2PR/(P+R)`。

下面只演示算术（取 §5.2 Full Model rho=0 的 TP=466、FP=15、FN=5，**不是 LLM 成绩**）：P = 466/481 = 96.88%，R = 466/471 = 98.94%，F1 = 932/952 = 97.90%。

**（6）成本**

K=5 的这一次调用约 1,095 input + 60 output tokens；K=100 约 15,400 input + 1,000 output。按 §7.2 的价格，GPT-6 Luna 的 K=100 listwise 约 ¥0.014/query，A+B 生产 36,883 次约 ¥540。

**（7）工程注意**

- 候选顺序用固定 seed 打乱，避免模型偏爱前面的候选；输出 `id` 映射回 candidate_id；
- 模型漏掉某个 id 或返回重复 id 时按解析失败处理（重试一次或记 0 分），错误率入表；
- 8GB 本地 9B 装不下 1.54 万 tokens；4B 实测可装（24k context）且 K=100 解析成功；2B 已做 3 档短名单 benchmark、精度不可用，生产未测；本地 listwise 作为正式方案仍需更大显存或更小 K；hosted API 方案先做精度与稳定性验证；
- `match` 字段只作辅助，阈值和指标用 `probability`。


### 7.4 Full Model 优于大模型基线的原因

> 这里的“优于”限定在当前各任务协议：任务A的 Full Model 为 16 维（含 10 个外源特征），新 GPT-6 Sol / DeepSeek A 程序为 9/33 个内部特征且没有外源；任务B的 Full Model 主模型为 44 维（DeepSeek B 的 34 个内部特征 + 10 个外源特征），新 GPT-6 Sol / DeepSeek B 程序为 25/34 个内部特征且没有外源。它不是“Full Model 结构在任意特征条件下都强于所有 LLM”的通用结论。

**（1）任务A：外源特征访问仍是主要差异。** Full Model 的 16 维中有 10 维来自外源 POI/行政资产：8 个 POI 组特征（`coords_available`、`coords_trust_both`、`poi_distance_m`、4 个距离分档、`poi_district_match`）和 2 个行政中心组特征（`admin_center_distance_m`、`admin_center_same`）。当前干净协议下，新 GPT-6 Sol / DeepSeek A 程序分别使用 9 / 33 个从允许源表构造的内部特征，没有上述 10 维外源特征；其 F1 为 96.49 / 62.52 / 26.40 / 1.91 和 96.40 / 63.03 / 26.10 / 10.12（rho=0/0.3/0.6/1.0），Full Model A 为 97.90 / 78.49 / 62.23 / 49.28。名称可用时二者接近，名称遮蔽后外源特征承担了 Full Model 的主要优势；这与旧 6 维隔离实验的方向一致。

**（2）任务A：Full Model 使用数值化、领域定制的特征和判别式 GBDT。** Full Model 不把 POI 距离、行政中心距离、距离分档、网格式匹配等证据序列化成文本 token，而是直接构造 16 维数值特征：树模型可以在“<100m / 100–300m / 300–1000m / ≥1000m”等阈值上切分，坐标不可用/不可信时有明确编码，训练样本再少也能稳定学到可解释的规则组合。新 A 程序虽然也使用内部结构字段，但没有 Full Model 的 10 维外源证据；名称遮蔽后，缺少这些输入的 GBDT 无法补回主要信号。

**（3）LLM 直接打分缺少稳定的概率校准，且成本/时延高。** 即使直接打分 prompt 中已经包含由外源数据生成的“证据”行和 Full Model top-100 短名单，GPT-6 Sol 与 Qwen3.5-2B 仍出现大量常数输出（100 个候选同分），GPT-6 还有明显的 validation/test 落差；在表 7.1-1 第二块，Full Model 同短名单对照的 F1 为 97.62 / 77.88 / 57.91，DeepSeek 为 97.70 / 73.66 / 36.11*（rho=0.6 只有 50/432 test），GPT-6 Sol 为 68.51 / 31.35 / 10.26，Qwen3.5-2B 为 76.67 / 4.63 / 3.82。只有 rho=0 的 DeepSeek 与 Full Model 基本持平且略高；名称遮蔽后，LLM 直接打分的排序和阈值稳定性明显下降。

**（4）工程成本与可复现性。** Full Model 全程本地训练/推理，无 API 费用、无外部服务时延，阈值和特征都可复现；GPT-6 Sol/DeepSeek API 调用有明确费用，Qwen3.5-2B 本地 3 档 benchmark 需要约 13.8 小时且精度不可用，GPT-6 直接打分还出现截断/常数输出。成本和时间不是最主要的科学原因，但它们决定了 Full Model 更容易迭代、复核和部署。

**（5）任务难度分层：简单场景下，更强/更贵的模型可能只是成本负担。** 在 rho=0（名称可用）时，任务A的 Full Model 为 97.90，新 GPT-6 Sol / DeepSeek A 程序为 96.49 / 96.40；任务B的 44 维 Full Model 为 99.70，新 GPT-6 Sol / DeepSeek B 程序为 98.19 / 99.34。两个任务在名称可用时都已接近饱和，差异小于高遮蔽场景；此时更贵的 API 调用不一定带来成比例收益。名称遮蔽提高后，Full Model 的特征访问、结构字段和校准 GBDT 的优势才变得明显。因此不能把 rho=0 的简单场景结论外推到整个任务A/B，也不能据此断言“更贵的模型必然更强”。

**（6）结论的边界。** 上面解释的是**当前协议下的特征访问差异、特征工程差异和系统能力差异**，不是“Full Model 的模型结构天生强于所有大模型”：

- 任务A的 Full Model 保留 10 个外源特征，新 A 程序没有外源；两者的差异不能全部归因于模型结构。
- 任务B的新 44 维 Full Model 保留外源十维并使用 DS 的 34 个内部特征；新 B 程序使用 25/34 个内部特征但没有外源。两类比较都不是严格同特征对照。
- B 的 44 维扩展使用更多 B 源表内部字段，包括普查编号、用途、材料、排查情况/结果、维修资金、是否纳入、隐患面积、业务状态等；地址特征在 name 被遮蔽时同步置零，没有用 test 标签训练或选阈值。但其中一些字段可能成为地址或记录身份的代理，不能把 B 的高分解释为“模型已经学会通用匹配”。
- Qwen3.5-4B 在 A/B 均运行失败；旧 22 维 B 结果、旧 6 维隔离实验和 GPT-25 实验保留为 legacy/对照，不是当前主结果。

**（7）训练/推理协议正确、特征丰富度** 这是本次新增的主要结论：

| 方法 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| Full Model（44维，DS-34内部 + 10外源） | **99.70** | **87.87** | **80.77** | **76.27** |
| 同特征 LightGBM（34内部，无外源） | 99.69 | 82.05 | 72.80 | 69.90 |
| 同特征 HGB（34内部，无外源，训练也遮蔽地址） | 99.70 | 82.06 | 72.79 | 69.93 |
| GPT-6 Sol B 程序（25内部，无外源，HGB） | 98.19 | 76.88 | 58.19 | 47.24 |
| DeepSeek B 程序（34内部，无外源，HGB） | 99.34 | 76.00 | 60.03 | 53.78 |

- **LightGBM 本身并未显示出对 HGB 的明显优势**：在相同 DS-34 内部特征、相同 B 训练对、相同 validation 阈值和 test 下，LightGBM（无外源）与 训练时也遮蔽地址的 HGB（无外源）几乎相同，F1 为 99.69/82.05/72.80/69.90 对 99.70/82.06/72.79/69.93。两者都是 GBDT，差异在舍入误差范围内。
- **此前 LightGBM 看似更强，是因为 DeepSeek 生成的 B 代码训练阶段没有遮蔽地址**：DeepSeek B 程序的 `_train_model` 使用 `mask_name=False`，而推理阶段又按 rho 遮蔽地址，造成训练/推理分布不一致。把同一 DS-34 特征的 HGB 按正确协议在训练时也遮蔽地址后，F1 从 99.34/76.00/60.03/53.78 提升到 99.70/82.06/72.79/69.93，正好追平 LightGBM。GPT B 程序在训练阶段是有遮蔽的。因此这部分差距是**代码训练协议质量**差异，不是 LightGBM 库的优势。
- **特征丰富度是主要来源**：Full Model 44 比同特征 HGB 34 多 10 个外源特征，F1 再高 **0.00 / 5.81 / 7.98 / 6.34**；相比旧 22 维，44 维在同样 LightGBM 下提升 **3.95 / 23.26 / 34.88 / 37.34** 个点。B 的训练行数没有增加，增加的是特征 schema、B 内部结构字段和 Full Model 的外源特征；因此“数据丰富度”更准确地说是**特征丰富度**，不是样本量。
- **结构字段是内部特征的主要增量**：去掉 DS 结构组（11 个特征）后，F1 在四档下降 0.48 / 11.08 / 17.62 / 16.77 个点；去掉 8 个 POI/坐标组特征后，高遮蔽下下降约 5.80 / 7.96 / 6.37 个点；去掉 2 个行政中心特征几乎不影响结果。由此看，B 的新优势主要来自内部结构字段和外源特征，而不是分类器实现。
- **高遮蔽下的覆盖与命中更稳**：44 维 Full Model 在 rho=0.3/0.6/1.0 的覆盖率/正例命中率为 86.06%/86.01%、77.96%/77.87%、94.61%/94.61%，显著高于旧 22 维的 70.35%/69.37%、60.31%/58.04%、72.41%/49.87%（旧值仅作历史对照）。
- **与 B 代码程序相比**：44 维 Full Model 比 GPT-6 Sol B 程序高 1.51 / 10.99 / 22.58 / 29.03 个 F1 点，比 DeepSeek B 程序高 0.36 / 11.87 / 20.74 / 22.49 个点。以 DeepSeek-34 为例，在 rho=1.0 时与代码的 22.49 点差距中，约 16.15 点来自代码训练阶段漏做地址遮蔽、约 6.34 点来自 Full Model 保留的 10 个外源特征；LightGBM/HGB 分类器差异可忽略。但这些代码程序没有外源特征，所以仍不是严格同特征对照。

因此，本章可以表述为：**在当前协议下，Full Model 的系统级优势主要来自任务A的 10 个外源特征、任务B升级后的 34 个内部结构字段 + 10 个外源特征，以及正确的训练/推理遮蔽协议和校准的判别式 GBDT。**LightGBM 与 HGB 都是 GBDT，本身没有显著高下；新 44 维 Full Model 的优势主要是特征丰富度与代码训练协议质量，而不是“LightGBM 库天生更强”。这个优势在名称遮蔽后的困难场景最大，但不是“Full Model 结构天生强于所有大模型”的通用结论，也不能把任务B的新 44 维结果与任务A的 16 维 Full Model 直接做绝对高低比较。

## 8 代码结构

| 模块 | 职责 |
|---|---|
| `configs/task_a.yaml`、`configs/task_b.yaml` | 全部实验参数：数据源与字段映射、split、特征 schema/组、候选池、遮蔽、模型、LightGBM、基线、阈值、输出 |
| `code/run_pipeline.py` | 统一入口：`--config` + `--stages main,baselines,merge`；A/B 共用 |
| `code/run_full_library_experiment.py`、`run_baselines_full.py`、`run_b_full_experiment_v2.py`、`run_b_baselines.py` | 旧入口，均为 `run_pipeline` 的薄包装（保留旧参数名） |
| `er/pipeline_config.py` | YAML 加载、默认值、模型/特征组校验 |
| `er/tasks.py` | 任务适配器：记录、gold、split、候选池（全库 / 区县阻断）；新增任务按 §3.3 在此注册 |
| `er/records.py` | A/B 共享记录补全：POI 字段、街道兜底、行政中心写回 |
| `er/assets.py` | 由 YAML `assets` 段重建 split / pairs 资产（A/B） |
| `er/runner.py` | 通用主实验与基线驱动、矩阵打分、阈值、聚合、merge |
| `er/eval.py` | 共享遮蔽、阈值直方图、min-max 归一化、集合指标与 query-set 输出 |
| `er/config.py` | 数据路径与任务字段配置 |
| `er/io.py`、`er/normalize.py` | 读取、字段标准化与文本相似度 |
| `er/geo.py`、`er/geo_asset.py`、`er/poi_candidate.py` | 坐标、可信 POI 与网格召回 |
| `er/gold.py` | 金标准与三态标签资产 |
| `er/candidate.py`、`er/candidate_pool.py` | 多通道候选召回与召回审计 |
| `er/split.py` | 实体簇 split |
| `er/mask.py`、`er/mask_sweep.py` | 名称遮蔽与候选池遮蔽实验 |
| `er/features.py`、`er/training_data.py` | 统一记录视图编码器（`pair_features` / `encode_row` / `encode_pair`、旧 16/22 维、特征组开关）；A 的成对特征与分层负例 |
| `.audit_work/llm_exp/full_model_expanded_b.py` 等 | 当前 B 44 维主模型（DeepSeek-34 内部 + 10 外源）的特征扩展、训练、阈值与消融脚本 |
| `er/experiments.py`、`er/lightgbm_model.py` | 成对模型、阈值与 LightGBM |
| `er/full_data.py` | 旧版全库数据加载（兼容） |
| `er/full_library.py` | 兼容层：向 `analyze_thresholds` / `run_ditto_geo` 转出 `er.eval` 辅助 |
| `er/baselines_classic.py` | Fellegi-Sunter、BM25F 基线 |
| `er/baselines_neural.py` | BGE-M3 基线 |
| `code/run_ditto_geo.py` | Ditto 输入注入 POI/行政地理证据的重训实验（表 7.1-1） |
| `er/model.py`、`er/output.py` | 小样本基线打分与集合输出 |
| `code/external/` | 外源资产重建：行政区划补全、区划表生成、复核清单、资产合并与命中率评估 |
| `code/er/b_data.py` | 任务 B 数据适配：合并表读取、gold、同址簇 split、22 维成对特征 |
| `code/build_b_assets.py` | 任务 B 实验资产生成（split / pairs / feature manifest） |
| `code/merge_b_results.py` | 任务 B 主对比 / 消融表合并 |
| `code/external/build_b_poi.py` | 任务 B 外源 POI 资产构建（征收处 / 奥格两侧地址地理编码） |
| `数据/任务B外源数据/` | 任务 B 外源 POI 与行政区划资产（§6） |
| `tests/` | 32 项回归测试 |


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
| 金标准 | 3,026 对（2,709 原始标注 + 317 外源补全） | mapping{sql_village_id=1680855546638295042、csv_yuyue_id=3556656f402e943645de829cc3fe6b17、match_type=精确匹配、source=原始标注、confidence=human、distance_m=空} …(共 13 列，省略 7 列)…；另一条：mapping{sql_village_id=1680855546638295042、csv_yuyue_id=72fb5d015b2cd8492ca8d9c7918e45ea、match_type=同名+坐标重合、source=外源坐标补全、confidence=high、distance_m=36.5} …(共 13 列，省略 7 列)… |
| 名称一致性 | 3,014 / 3,026 = 99.6%；名称变体 15 条（0.5%） | query{village_id=1913116619834302465、village_name=荣泰苑、area_name=开州区} …(共 20 列，省略 17 列)…；candidate{愉悦安=634dd45dc0cc996ef24ea40e5695ecc5、小区名=泰苑、区县=开州区、地址=开州区云枫街道睡佛路131号} …(共 14 列，省略 10 列)… |
| 坐标可信 / 可用 | asset1 可信 9,451 / 12,042；正例 2,965 个 pair 有坐标、61 个无坐标 | 可信：asset1{表=物业处、记录ID=1704428247587983362、名称=山水家园、区县=江北区、level=住宅区、经度=106.487122、纬度=29.565839、可信=True} …(共 20 列，省略 12 列)…；不可信：asset1{表=物业处、记录ID=1704679178720219137、名称=六福苑、区县=江北区、level=兴趣点、高德区县=沙坪坝区、不可信原因=区县不符(高德=沙坪坝区)} …(共 20 列，省略 13 列)… |
| 行政中心解析 | query 8,780 / 8,782；candidate 3,260 / 3,260；4 个 pair 未解析 | asset2{区县=武隆区、行政区划=凤山街道、级别=street、中心经度=107.664086、中心纬度=29.346845} …(共 13 列，省略 8 列)… |
| 外源地理 POI | 12,042 行（物业处 8,782 + 房交 3,260；可信 9,451） | asset1{表=物业处、记录ID=1704428247587983362、名称=山水家园、区县=江北区、level=住宅区、经度=106.487122、纬度=29.565839、可信=True} …(共 20 列，省略 12 列)… |
| 行政地理 | 1,094 行（40 个区县；1,086 个街道 + 8 个兜底单元） | asset2{区县=万州区、区县adcode=500101、行政区划=牌楼街道、级别=street、中心经度=108.375202、中心纬度=30.797249} …(共 13 列，省略 7 列)… |
| 评估划分 | 实体簇 2,015 / 432 / 432；pair 2,114 / 452 / 460 | split_entities{entity_type=query、entity_id=1680855546638295042、component_id=component-000002、split=test、seed=13}（5 列全列） |
| 成对资产 | 8,454 / 1,788 / 1,835（负例 3 倍） | pairs_train{query_id=1704428247587983362、candidate_id=923e91e031e69f5087135c88bd651ac7、label=0、split=train、match_type=full_hard_negative} …(共 23 列，省略 18 列)… |
| 外源调用 | geocode 14,985；regeo 3,373；district 57；raw 15,920 条唯一响应 | geocode{query=重庆市江北区大石坝街道山水家园、location=106.487122,29.565839、level=住宅区} …(响应字段省略)…；regeo{location=106.569350,29.639287、district=两江新区、township=金山街道} …(响应字段省略)… |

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
  --version split-v1
```
以任务A为例，
这条命令只有一个输入文件：邻接表`数据/A_mission_匹配映射_v2.csv`（3,026 行，SHA-256 `8a4bee5c0d9dbf3d15041e346f055495a59d3b9198b7e4f3877a1ee1a8e7caa5`），实际读取的字段只有 `sql_village_id` 和 `csv_yuyue_id` 两列 ID。**本命令不读任务 B**，映射路径由 `er/config.py` 的 `MAPPING_PATH` 固定。

**第 1 步** · 读边。 从邻接表 数据/A_mission_匹配映射_v2.csv 取两列 ID，得到 3,026 条 (小区ID, 房源ID)。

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
| 1 query + 1 candidate | 2,754 | 普通一对一 gold |
| 1 query + 2 candidates | 107 | 一个小区对上两个房源 |
| 1 query + 3 candidates | 7 | 同上 |
| 1 query + 4 candidates | 6 | 同上 |
| 1 query + 5 candidates | 1 | 示例之外最"多对一"的一个 |
| 2 queries + 1 candidate | 4 | 两个小区同时主张同一个房源 |

**第 3 步** · 划分train/validation/test数据集
使用哈希排序（实际上就是一次随机）后，将数据集train validation test的物理实体各自划分为 2,015 / 432 / 432 即 70.0% / 15.0% / 15.0%，放在split_entities.csv 文件内。如果是"pair 单位"，train/validation/test 应该是 2,114 / 452 / 460；如果写"候选库单位"，是 2,111 / 451 / 460。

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
输入任务A的3个文件和外源的2个文件的excel表格，3个文件所属的任务A的mapping 里只有正例（3,026 条），一条负例标签都没有，所以需要构造。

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

**B 任务独有：6 个结构字段（17–22）**

B 在这 16 维基础上再追加 6 个源表结构字段的匹配特征，共 22 维；这 6 维是 B 独有，A 没有对应源字段：

| # | 特征 | B 源字段（征收处 / 奥格） | 怎么算 | 备注 |
|---|---|---|---|---|
| 17 | year_match | 建成年份 `EL` / `R` | 两侧字段都非空且完全相等 → 1 | 当前为字符串精确匹配 |
| 18 | floors_match | 层数 `EK` / `Q` | 同上 | 当前为字符串精确匹配 |
| 19 | manager_match | 管理单位 `EJ` / `O` | 同上 | 组织名未做后缀归一化 |
| 20 | builder_match | 建设单位 `EI` / `M` | 同上 | 缺失时记 0 |
| 21 | owner_match | 所属单位 `ER` / `BC` | 同上 | 组织名未做后缀归一化 |
| 22 | status_match | 业务状态 `EC` / `DF` | 同上 | 类别精确匹配 |

当前实现是去掉首尾空格后的精确相等（`int(bool(left and right and left == right))`），没有做年份/层数的数值归一化，也没有做组织名相似度或“有限公司/有限责任公司”后缀归一化；因此 `"2000"` 与 `"2000.0"` 目前会判 0。B 的 28,101 条同行 gold 上，这 6 个字段在非空值上基本逐字相等（year/floors/manager/builder/owner 均为 100%，status 为 99.99%），所以当前精确匹配在 gold 上仍能全部命中；这 6 维在 B 的配置里归为 `structure` 组，E4a `remove structure` 就是去掉它们。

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
| 测试集 `pairs_test.csv` | 1,835 行 | 正例 460 + 负例 1,375；实体簇 432；只汇报 |
| **合计** | **12,077 行** | 正例 3,026 + 负例 9,051；正例合计等于 §2.2.2 的金标准 3,026 |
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
| 特征维度 | 22 维 | 源表 16 个维度 + 6 个计算维度（计算维度同 A：`poi_distance_m`、`poi_distance_lt_100m`、`poi_distance_100_300m`、`poi_distance_300_1000m`、`poi_distance_gt_1000m`、`admin_center_distance_m`） |
| 文件列数 | 29 列 | 7 个元数据列 + 22 维特征 |
| `feature_manifest.json` | — | 只记 29 列字段白名单、工作簿与 POI 资产及三份 pairs 的 SHA-256、负例政策、`split_seed=13`、`negative_ratio=3`；不存向量 |

两套资产口径：负例按 `--negative-ratio 3`（3 × gold 数）构造并按 query 去重；A 的个别 query 因同 split 候选池不足略少于 3 倍（训练 6,340 / 6,342、验证 1,336 / 1,356、测试 1,375 / 1,380），B 恰为 1:3（59,160 / 12,618 / 12,525 均为正例的 3 倍）。特征向量没有单独文件，就是三份 CSV 的后 16 / 22 列；两份 `feature_manifest.json` 只记列白名单、指纹和负例政策，不存向量。三份 pairs 与 manifest 是 §4.1–§4.2 / §7.6 正式实验的输入；一旦重建即视为新数据版本，必须重新记录指纹。

## 3 通用适配器

A/B 的代码边界按“数据制备 → 方法”切开：

- **划分之前（数据制备）允许不同**：数据源、记录视图、金标准、候选池、负例采样、split 单位、B 的 6 个结构字段、POI 来源。这些由 `er/tasks.py` 的任务适配器和 `configs/*.yaml` 的 `data` / `assets` 段表达，不是方法差异。新增任务只需要新增 adapter 和 YAML。
- **划分之后（pairs_train/validation/test 与 feature_manifest 冻结起）必须相同**：`er/features.py` 编码 → `er/runner.py` 训练/打分 → `er/eval.py` 阈值与集合指标。A/B 没有 `if task ==` 分支，差异只剩 YAML 参数和输入文件。

| 项 | 任务 A | 任务 B | 载体 |
|---|---|---|---|
| 入口 | `run_pipeline.py --config configs/task_a.yaml` | `--config configs/task_b.yaml` | 同一脚本 |
| 特征编码 | `er/features.py`：`pair_features` / `encode_row` / `encode_pair` | 同左 | 同一实现 |
| schema | 16 维 | 22 维（16 + 6 结构） | `features.schema` |
| 候选池模式 | full | district | `candidates.mode` |
| 遮蔽 | 小区名两列置零 | 房屋地址文本置空（同名两列） | `masking` + 数据 |
| 模型 | 规则 + Full/E1/E2（E3 复用规则行） | 规则 + Full+structure/E1/E2/E3/E4a | `models` |
| 基线 | FS/BM25F/BGE | 同三个 | `baselines` |
| 阈值/指标 | 20,000 桶直方图、micro/macro、覆盖率、正例命中率 | 同左 | `er/eval.py` |
| 评估元数据 | query_state / label_caveat / candidate_pool | 不同取值 | `evaluation` |
| 输出 | `code/full_library_results_disk_v6/` | `code/b_results_v2/`、`code/b_baseline_results/` | `output` |

### 3.1 YAML 如何驱动一次运行

`run_pipeline.py` 只做四件事：读 YAML、构造 `TaskData`、按 `--stages` 调度、合并结果。`er.pipeline_config.load_config` 的处理顺序是：

1. 读 `configs/*.yaml`，与 `DEFAULT_CONFIG` 深度合并，YAML 只写与默认值不同的项；
2. 相对路径统一按仓库根目录解析，`data.source` 中的每个文件转成绝对路径；
3. 校验 `task`、`features.schema`（base16/base22）、`masking.fields ⊆ schema`、`models` 非空；`groups: all` 展开后与 schema 取交集（A 的 Full Model 因此不会包含 structure 组）；
4. 应用命令行覆盖（`--ratios`、`--models`、`--methods`、`--output-dir`、`--seed`），再由 `--stages` 决定执行哪些阶段。

| YAML 段 | 读取方 | 作用 |
|---|---|---|
| `task` / `data` | `pipeline_config` + `tasks.load_task` | 选 adapter、源文件、split manifest/seed、字段映射 |
| `assets` | `assets.build_assets` | `--stages assets` 重建 split/pairs：split 比例、seeds、负例倍率、candidate_source |
| `features` | `tasks.py` + `runner.py` | `schema` 决定 16/22 维；结构字段固定为 6 个 `*_match`，`structure_source` 仅作来源记录 |
| `candidates.mode` | `tasks.py` + `runner.pool_indices` | full / district，决定每个 query 的候选下标 |
| `masking` | `runner.mask_rows` + `eval.mask_flags` | 遮蔽字段、seed、rho 列表 |
| `models` | `runner._train_model` | 每个配置的特征组；`rule: exact` 只取 name_exact |
| `lightgbm` | `runner._train_model` | 超参、轮数、早停、线程数 |
| `evaluation` | `runner` + `eval.aggregate_predictions` | 直方图桶数、query_state、label_caveat、candidate_pool 列、候选数口径 |
| `baselines` | `runner.run_baselines` | 方法清单、归一化方式 |
| `scoring` | 预留 | 当前统一内存矩阵；`cache_dir` / `batch_size` 暂未参与计算 |
| `output` | `run_pipeline` / `runner` | 结果目录、comparison/manifest 文件名、query-set 命名、merge 输出 |

从 A 切到 B 时，方法链上最关键的两个键如下（`models` 另多一个 E4a / Full+structure 配置，`evaluation` 提供评估元数据）：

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
| `schema` / `mask_fields` / `candidate_mode` | 从 YAML 落到该任务的 16/22 维、遮蔽列、full/district |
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
| **Full Model** | 94.59 / 98.91 / 96.71 | 94.14 / 66.30 / 77.81 | 95.91 / 45.87 / 62.06 | 98.10 / 33.70 / 50.16 |
| 主字段精确匹配 | 91.38 / 99.13 / 95.10 | 88.66 / 47.61 / 61.95 | 84.15 / 15.00 / 25.46 | 0.00 / 0.00 / 0.00 |
| Fellegi-Sunter | 94.58 / 98.70 / 96.60 | 92.77 / 47.39 / 62.73 | 68.10 / 17.17 / 27.43 | 4.03 / 88.70 / 7.72 |
| BM25F | 89.90 / 94.78 / 92.28 | 88.19 / 45.43 / 59.97 | 40.08 / 21.09 / 27.64 | 8.72 / 37.39 / 14.14 |
| BGE-M3 | 85.91 / 96.74 / 91.00 | 76.28 / 41.96 / 54.14 | 30.40 / 16.52 / 21.41 | 6.10 / 38.48 / 10.54 |

rho=0 时最强基线为 Fellegi-Sunter（F1 96.60），Full Model 为 96.71；rho=0.3 时最强基线为 Fellegi-Sunter（F1 62.73），Full Model 为 77.81；rho=0.6 时最强基线为 BM25F（F1 27.64），Full Model 为 62.06；rho=1.0 时最强基线为 BM25F（F1 14.14），Full Model 为 50.16。

需要说明：`rho=1.0` 时名称列全部为 0，规则基线的 validation 分数只有一个桶，阈值取 `+inf`，test 输出空集（recall 0、F1 0）；Fellegi-Sunter 仍能依靠区县/街道/类型等非名称字段工作（P 4.03、R 88.70、F1 7.72）。该档比较以 F1 为准。

任务A 的 LLM 短名单条件基准已并入第 6 章开头的 **表 6-1**（第二块）；该块采用 Full Model top-100 短名单、100 validation 选阈值，不能与本表全库主对比逐项比较。完整协议与限制见表 6-1 下方。

### 5.3 消融

消融只改变 Full Model 的单一组件或打分器；E3 直接把 LightGBM 换成 `name_exact` 规则，复用主对比的规则结果，不重复计数。覆盖率 = 有非空预测的 test query 比例；正例命中率 = 至少返回一个正确候选的正例 query 比例；两者都越高越好。

> **为什么消融表不用 P/R 作主指标**：P/R 处于不同工作点，不能横向比较；P 可被“少答”刷高（如 E2 在 rho=0.6：P 50.31、R 17.61、覆盖率 19.44%），R 可被“全答”刷高（如 E2 在 rho=1.0：R 94.13、覆盖率 99.77%、F1 7.38%）。F1 是阈值选择准则，覆盖率回答“是否作答”，命中率回答“作答是否正确”。新的三个指标更合理。

**表 5.3 消融（每格：F1 / 覆盖率 / 正例命中率，%）**

| 消融设置 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| **Full Model** | 96.71 / 99.07 / 99.07 | 77.81 / 68.98 / 68.52 | 62.06 / 48.38 / 47.69 | 50.16 / 35.42 / 34.95 |
| E1 remove admin center | 96.23 / 100.00 / 100.00 | 77.65 / 68.75 / 68.29 | 63.57 / 50.00 / 49.07 | 49.68 / 34.95 / 34.49 |
| E2 remove POI | 96.71 / 99.07 / 99.07 | 62.73 / 49.54 / 49.31 | 26.09 / 19.44 / 18.52 | 7.38 / 99.77 / 94.44 |
| E3 去 LightGBM（主字段精确匹配） | 95.10 / 99.07 / 99.07 | 61.95 / 49.77 / 49.31 | 25.46 / 16.90 / 15.74 | 0.00 / 0.00 / 0.00 |

- **POI 是名称缺失条件下的主要增量**：与 E2（去掉 POI、保留行政中心）相比，Full Model 在 rho=0.3 / 0.6 / 1.0 的 F1 高 15.08 / 35.97 / 42.78 个百分点；覆盖率同时从 68.98% / 48.38% / 35.42% 变为 49.54% / 19.44% / 99.77%。rho=0 时两者 F1 持平（96.71），说明名称可用时 POI 不提供额外信息；rho=1.0 时 E2 的 99.77% 覆盖率是“几乎全答”的退化，F1 只有 7.38%，不能当作更好。
- **行政中心特征没有稳定增量**：E1 与 Full Model 的 F1 差在四个 rho 上均不超过 1.51 个百分点，方向随 rho 变化（rho=0.6 时 Full Model 反而低 1.51 个百分点）；覆盖率也基本同量级（rho=0.6 时 E1 50.00% vs Full 48.38%）。行政中心与 `street_match`/`area_match` 高度共线，这是可解释的负结果。
- **去掉 LightGBM 后规则明显退化**：E3 直接用 `name_exact` 规则替代学习模型，F1 相对 Full Model 在 rho=0 / 0.3 / 0.6 / 1.0 下降 **1.61 / 15.86 / 36.60 / 50.16** 个百分点；覆盖率从 99.07% / 68.98% / 48.38% / 35.42% 变为 99.07% / 49.77% / 16.90% / 0%。名称完整时规则已接近 Full（95.10 vs 96.71），名称缺失后规则无法利用 POI/行政证据，说明 LightGBM 的价值主要是把非名称证据组合进排序。
- rho=1 时所有模型都失去名称；E2 还额外失去 POI，只剩在区县池内高度同质的行政/类型/行政中心特征，排序能力大幅下降。validation 最大 F1 的切点因此下移，变成几乎全答；大量负例 candidate pair 被纳入预测集合，precision 崩塌，F1 反而下降。覆盖率和命中率只是“答得多”的机械结果，不代表区分能力变强。




### 5.4 阈值选择与工作点

阈值是什么？模型输出的是概率，而不是true false，需要一个分界点把连续分数切成“预测为正/负”。把 validation 完整候选集的分数放进 20,000 个桶，第一个桶装下0 ~ 1/20000之间的分数，第二个桶装下0.00005 ~ 0.00010之间的分数，累计正负例数量，从高到低计算每个切点的F1值，选 F1 最大的切点作为 τ；test 上 score ≥ τ 判正、score < τ 判负。

> **单桶 / 全答退化：** 如果 validation 的所有分数落在同一个桶（例如 rho=1.0 且名称列全 0 的规则基线），或者最大 F1 切点把 validation 的全部候选都收进来（“全答”最优），都视为没有可区分的工作点，阈值取 `+inf`，test 输出空集（recall 0、F1 0），而不是用“全答”制造 recall=1 的假象。

**各 rho 的选定阈值与工作点（Full Model）**

| rho | 选定 tau | validation F1 | test Precision | test Recall | test F1 | 覆盖率 | 正例误拒率（越低越好） |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.786 | 98.47 | 94.59 | 98.91 | 96.71 | 99.1% | 0.9% |
| 0.3 | 0.902 | 78.80 | 94.14 | 66.30 | 77.81 | 69.0% | 31.0% |
| 0.6 | 0.910 | 59.70 | 95.91 | 45.87 | 62.06 | 48.4% | 51.6% |
| 1.0 | 0.929 | 47.91 | 98.10 | 33.70 | 50.16 | 35.4% | 64.6% |

**rho=0.6 的阈值明细**

| tau | validation F1 | test Precision | test Recall | test F1 | 覆盖率 |
|---:|---:|---:|---:|---:|---:|
| 0.7 | 16.61 | 9.45 | 76.30 | 16.81 | 91.4% |
| 0.8 | 39.75 | 34.10 | 54.57 | 41.97 | 67.8% |
| 0.85 | 36.97 | 35.28 | 50.00 | 41.37 | 63.9% |
| 0.88 | 38.40 | 40.36 | 48.70 | 44.14 | 56.2% |
| 0.9 | 38.12 | 40.65 | 48.70 | 44.31 | 56.2% |
| 0.905 | 37.62 | 40.44 | 48.26 | 44.00 | 56.0% |
| 0.908 | 35.56 | 39.63 | 46.52 | 42.80 | 54.4% |
| 0.91（验证集选定） | 59.70 | 95.91 | 45.87 | 62.06 | 48.4% |
| 0.912 | 58.19 | 95.79 | 44.57 | 60.83 | 47.2% |
| 0.92 | 58.19 | 95.79 | 44.57 | 60.83 | 47.2% |
| 0.95 | 57.81 | 95.88 | 40.43 | 56.88 | 42.8% |

上图的tau就是桶的分界点，可以看到阈值并不是乱定的，当遮蔽率固定的时候，桶的F1值最大，那这个桶的分界点就作为阈值，可以看到，它的F1相关指标也是最好的，说明是合理选的，不是乱选。

需要如实说明的阈值行为：在 rho=0.6 时，`[0.90, 0.91)` 区间集中了 331 个候选且以假阳性为主，阈值从 0.908 提高到 0.910 时 Precision 从 39.63% 跳到 95.91%、覆盖率从 54.4% 降到 48.4%。这一定位为**工作点敏感**，不是模型能力结论：当前全局单一阈值偏保守，高遮蔽档下约一半正例 query 输出空集。覆盖率与正例误拒率因此作为限制报告，不放进优势结论。

### 5.5 输出核验与限制

已核对：32 个 comparison 组合（4 个 rho × 8 个唯一配置：6 个主对比 + 2 个额外消融；E3 复用主对比的规则行，不新增唯一配置）；每个 query-set 文件均有 432 个唯一 query；各行 `prediction_count` / `gold_count` 与 JSON ID 列表长度一致；每个 rho 的 pair 混淆矩阵总数均为 432 × 3,260；预测列表无重复，且预测与 gold candidate ID 均属于标准化后的 3,260 条候选记录。

- `unknown` query 未作为负例，且本轮没有独立确认的 `confirmed_empty`，因此不报告严格拒识率或业务特异度。
- 非 mapping 候选按负例计仅在当前 mapping 完整的假设下成立；需人工复核抽样 FP/FN 后再作业务结论。
- `rho=0` 指不遮蔽名称；其余 rho 在训练、validation 和 test 数据中按实体哈希规则遮蔽。
- 固定候选库实验未改变候选召回，所以不能替代 `end_to_end` 名称遮蔽召回实验。
- A 查询侧没有独立地址字段；Full Model 与 E1 的差异只来自两维行政中心特征。
- 主对比中的外部基线不使用 POI 外部资产，这是 Full Model 的优势来源之一，不能把基线落后全部归因于模型结构；表 6-1 中的 Ditto + GEO 重训版使用该资产。

## 6 深度学习模型、大模型与 Full Model 在任务A上的专项对比

**表 6-1 任务A 的 Code-AutoML、LLM 直接打分与 Ditto+GEO 汇总（原表 6.7-1、5.2-1 合并；每格 P/R/F1，%）**

| 方法 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| **LLM 自行决定（全库候选；§6.7）** | | | | |
| Full Model（§5.2） | 94.59 / 98.91 / 96.71 | 94.14 / 66.30 / 77.81 | 95.91 / 45.87 / 62.06 | 98.10 / 33.70 / 50.16 |
| GPT-6 Sol 写程序 | 94.59 / 98.91 / 96.71 | 90.98 / 72.39 / **80.63** | 89.49 / 53.70 / **67.12** | 90.17 / 45.87 / **60.81** |
| DeepSeek V4.1-Flash 写程序 | 94.25 / 99.78 / **96.94** | 94.03 / 65.00 / 76.86 | 95.98 / 41.52 / 57.97 | 97.22 / 30.43 / 46.36 |
| Qwen3.5-4B 写程序 | 94.59 / 98.91 / 96.71 | 93.36 / 58.04 / 71.58 | 80.20 / 34.35 / 48.10 | 80.47 / 22.39 / 35.03 |
| **LLM 直接打分（top-100 短名单；§5.2）** | | | | |
| Full Model（同短名单对照） | 93.12 / 100.00 / 96.44 | 94.06 / 65.43 / 77.18 | 95.48 / 41.30 / 57.66 | 未跑 |
| DeepSeek V4.1-Flash | 93.84 / 99.35 / 96.52 | 90.03 / 60.87 / 72.63 | 81.25 / 23.64 / 36.62* | 未跑 |
| GPT-6 Sol | 51.62 / 97.17 / 67.42 | 43.12 / 25.22 / 31.82 | 15.58 / 7.83 / 10.42 | 未跑 |
| Qwen3.5-2B（本地部署；100 val 子集） | 77.38 / 74.35 / 75.83 | 2.33 / 72.46 / 4.51 | 2.11 / 18.43 / 3.78 | 未跑 |
| **传统深度学习模型** | | | | |
| Ditto + GEO外源数据 | 94.56 / 98.26 / 96.38 | 56.36 / 47.17 / 51.36 | 89.21 / 46.74 / 61.34 | 89.04 / 42.39 / 57.44 |

**协议与限制（合并表）**

- **第一块（Code-AutoML，§6.7）**：任务A全库候选（每 query 3,260），4 档 rho，validation+test 全库重训/推理，阈值只用 validation，test 只汇报；每模型最终只采用 1 个有效程序，未做 10 次尝试均值/最好值选择；DeepSeek 程序由当前会话生成、未走外部 API。Code-AutoML 的推理者是生成程序（本次为 GBDT），不是 LLM 直接逐对判定，不能据此声称 LLM 直接判定更强；详见 §6.7。
- **第二块（LLM 直接打分，§5.2）**：每个 query 先取 Full Model top-100 短名单，listwise K=100；validation 取 100 个随机 query 选阈值，test 为 432 个；只跑 rho=0/0.3/0.6，rho=1.0 未跑。短名单 gold 召回上限（test 432 / validation 100）：rho=0 为 100/100，rho=0.3 为 96.4/98.0，rho=0.6 为 94.6/97.0。带 `*` 的 DeepSeek rho=0.6 只完成 50/432 test（余额耗尽），不能当作完整 benchmark。
- **GPT-6 Sol 退化输出**：100 个候选同分的常数输出，test 为 7/432（rho=0）、80/432（rho=0.3）、77/432（rho=0.6）；validation 为 0/100、21/100、24/100。rho=0 的 validation F1=97.12 与 test F1=67.42 落差明显，稳定性不足，不建议作为正式结论。
- **Qwen3.5-2B 本地补充**：完整运行使用 433 validation + 432 test × 3 rho，共 2,595 次，实测累计 13.8 小时（平均 19.1 秒/次），无 API 费用。表中为与其他 LLM 行同协议采用 100 validation 子集选阈值（test F1 75.83 / 4.51 / 3.78）；改用全部 433 validation 时，test P/R/F1 为 77.30 / 74.78 / 76.02、2.33 / 69.78 / 4.50、2.18 / 51.96 / 4.18（rho=0/0.3/0.6）。Qwen 额外加了“概率最多两位小数”的格式约束；test 常数输出 47/432、158/432、222/432，validation 53/433、162/433、231/433；高遮蔽下 precision 仅约 2%，即使只看非常数 query，rho=0.3/0.6 的 F1 也只有 5.87/5.46。结论：Qwen3.5-2B 在名称遮蔽的 listwise 场景下不可用。
- **第三块（Ditto + GEO，外源证据；传统深度学习模型）**：这是判别式深度匹配模型（Chinese RoBERTa + GEO token），属于传统深度学习模型，与生成式 LLM 的直接打分不同，也不是 Code-AutoML；使用全库 3,260 候选、4 档 rho、test 432。它直接使用外源 POI/行政地理证据，因此单独列为一类；把它并在“LLM 直接打分”里会混淆生成式大模型与判别式深度模型的类别。

### 6.5 扩展到大模型基线的成本与时间预算（含初步实测）

若要回答“是否比 GPT/Claude 类大模型更强”，还需增加 LLM 基线。**benchmark 若运行，按全库候选**（任务A 3,260 个 / 任务B 区县阻断后平均 1,134 个），用 listwise（一个 query 一次调用看全部候选），不做 top-100 截断。**生产**上为了降本，才由 Full Model 的全库打分排序取 top-100 短名单（该短名单对 LLM 有利，相当于把 Full Model 认为最像的候选直接交给对手）；在该短名单上，rho=0.3 / 0.6 / 1.0 的 gold 召回分别为 96.4% / 94.6% / 93.9%（本机缓存复算，432 个 test query 的 macro），K=50 / K=200 的对应上限为 94.4/90.6/89.2% 与 98.4/97.2/96.9%；K=100 是上限与成本的折中。K=100 时每个 query 有 3,160 个候选不进 prompt，但其中漏掉的 gold 只有约 17–29 个 pair（460 个 gold 中），其余是负例；短名单指标是条件于 top-100 的，不能与 §5 全库结果直接比较。下表只估算生产（listwise，K=100）成本；全库 benchmark 的成本见下面“全库 benchmark（listwise）”条目。

为避免和“基线模型”混淆，本节把上线后的全量口径称为**生产**：全部业务 query（任务A 8,782 个，任务B 28,101 个），每个 query 用 K=100 短名单；**基准版不在此表**。

- **短名单怎么生成（按 query、按 rho）**：① 用该 rho 的遮蔽条件，对 query 的全部候选（任务A 3,260 个；任务B 为区县阻断后的平均 1,134 个）计算 Full Model（每个 rho 重训的版本）的 16/22 维特征并打分 p(q,b)；② 对 p 降序排序（同分按 candidate_id 升序）；③ 取前 100，得到该 query 的短名单；④ 生产时按 query 生成。LLM 用这份 100 个（顺序打乱），Full Model 也在这同一份 100 个上重算。这是 **GBDT 标量概率矩阵**每行排序取前 100，不是 embedding 向量矩阵的 cosine；BGE-M3 的余弦排序是另一条基线，不用于主短名单。
- **调用量（listwise）**：调用数 = query 数，不是记录行数。生产口径：任务A 8,782 个 query 各 1 次调用（每次 100 个候选）；任务B 28,101 次；A+B 合计 36,883 次/轮。
- **固定成本与重复系数**：A+B 统一视图 6.8 万条、每条约 60 tokens，一次性读完约 4.1M tokens（在 1M 上下文下不可行，只作信息量下界；按低价档计约 $0.4–0.6）。实际计费 = 信息量 × 重复系数 × 单价：生产 listwise 每个 query 只发一次候选列表，任务A 生产 1.35 亿 input tokens（8,782×15,400）、A+B 生产 5.68 亿（36,883×15,400）；全库 listwise 任务A 约 43.0 亿（8,782×48.97 万）、A+B 约 90.9 亿。所以数据本身是固定的，贵的是“重复比较”；可控杠杆是 K、listwise、prompt caching（重复前缀部分按 1/6–1/50 计价）和模型单价。token 数仍随 tokenizer 略有差异，实际以 API 返回的 usage 为准。
- **为什么不能把全部记录放进一次会话**：任务A+B 的统一记录约 6.8 万条（A 12,042 + B 56,202；把 B 原始两表也算上约 12 万条），按每条约 60 tokens 计，输入约 4M tokens，已超过常见 1M 上下文；若把 A+B 全部候选对（A 2,863 万 + B 区县阻断约 3,187 万对）的判断结果压成输出，需要数千万 tokens，远超 384K 输出上限。更关键的是，这是 all-pairs 判定而不是逐行标注，模型无法在一次前向里可靠完成百万级比较，也拿不到可算 P/R/F1 的逐对分数。
- **直接输入第2章数据集会怎样**：把统一视图 6.8 万条一次性输入（约 4.1M tokens）不可行；按 query 输入候选列表就是 listwise；若直接输入 pairs_test.csv（A 1,835 + B 16,700 对），按 query 分组做 listwise（A 432 query、B 4,175 query，每 query 约 4 个候选）约 460 万 input tokens、费用约 $0.5–0.8，但候选集从 3,260 个缩到约 4 个，F1 不可与 §5 的全库结果比较，只能作为“受限候选集”的 LLM 基线并明确标注；把 pairs_train（A 8,454 + B 78,880 对）当训练集做微调则是另一种基线，微调后推理仍按生产公式计费。若只是想避免逐对调用，可以只把 6.8 万条记录各编码一次（embedding 约 4.1M tokens、$0.1–0.5），再用向量相似度匹配；但这属于 BGE-M3 那类 bi-encoder，不是 LLM 判定，§5 已有该基线。
- **listwise 的调用与成本**：把一个 query 的 100 个候选放进同一个 prompt，调用数 = query 数：任务A生产 8,782 次、任务B生产 28,101 次、A+B 生产 36,883 次；单次 prompt 约 1.54 万 tokens（含系统，K=100，当前模板）。listwise 有位置偏差和漏判，需要打乱顺序并用 id 映射；8GB 本地 9B 装不下 1.54 万 tokens，4B 实测可装（24k context，约 3.8GB 显存），9B 需更大显存或更小 K。全库 listwise（每 query 3,260 个候选）单次约 48.9 万 tokens，低价档任务A约 $458–1,358，技术上勉强可行，但 3,260 路一次判定的位置偏差/漏判严重，不作为主协议。完整算例见 §6.6。
- **单次请求（listwise，K=100）**：约 15,400 input tokens（系统约 306 + 用户约 15,095，含 100 个候选及 GEO 证据）+ 约 1,000 output tokens，关闭思考模式；若开启思考，输出 token 会大幅增加，费用与耗时同比例上升。
- **价格与耗时**：API 以美元计价、本地电费以人民币计价；API 价格为 2026-12 公开价，耗时按 16 并发、15 s/次（listwise）估算（实际受 RPM 限制，Batch 约 24 h）；本地耗时按 RTX 4060 Laptop 8GB 实测带宽（155 GB/s）估算；电费按 ¥0.6/kWh、100 W 计（4B listwise 实测功耗约 91–120 W），不含 GPU 折旧。
- 两表只含成本与时间（表 6.5-2 另含本地执行时间），**不含精度**；实际模型 ID、价格与可用性以运行日为准，需连同温度、max_tokens、思考开关一起记录。

**表 6.5-1 赛道一：LLM 直接打分（listwise，生产口径，K=100；API 费用为 USD；本地 8GB 标可行性/电费）**

| 方案 | 部署 | listwise 生产 A+B 费用 | listwise 生产 A+B 耗时 |
|---|---|---:|---:|
| GPT-4（legacy，$30/$60） | API | $19,253 | ≈10 h |
| GPT-4.1（$2/$8） | API | $1,431 | ≈10 h |
| GPT-5（$1.25/$10） | API | $1,079 | ≈10 h |
| GPT-6 Astra（$10/$50） | API | $7,524 | ≈10 h |
| GPT-6 Sol（$2/$10） | API | $1,505 | ≈10 h |
| GPT-6 Luna（$0.10/$0.50） | API | **$75.2** | ≈10 h |
| Claude Opus 5.5（$4/$20） | API | $3,010 | ≈10 h |
| Claude Sonnet 5.5（$2/$10） | API | $1,505 | ≈10 h |
| Claude Haiku 5.5（$0.10/$0.50） | API | **$75.2** | ≈10 h |
| DeepSeek V4.1-Flash（谷时） | API | **$107** | ≈10 h |
| Qwen3.5-9B IQ4_XS | 本地 4060 8GB | 不可行 | 不可行 |
| Qwen3.5-4B Q4_K_M | 本地 4060 8GB | ≈¥16–20（电费） | ≈300 h（实测 29.3 s/次） |
| Qwen3.5-2B Q4 | 本地 4060 8GB | 未测 | 未测 |

> 时间按 16 并发、15 s/次（listwise）估算；实际受 RPM 限制，Batch 约 24 h。本地 8GB 9B 因 1.54 万 tokens 超显存不可行；4B 已实测（A test 3 个 query、rho=0、K=100 短名单）：listwise prompt 约 11,500 tokens、输出约 1,500 tokens，稳态 29.2–29.3 s/次（首次 189.4 s，含 72.4 s 加载），100/100 个候选解析成功；按 36,883 次外推约 300 h（12.5 天）、电费约 ¥16–20（91–120 W）。2B 已做 3 档短名单 benchmark（2,595 次，平均 19.1 秒/次），但精度不可用；生产口径未测。

**表 6.5-2 赛道二：LLM 写程序（代码合成；输入 schema + 20 个训练样例，输出一段程序）**

| 方案 | 单次生成费用 | 10 次尝试费用 | 10 次生成耗时 | 本地执行耗时（6,050 万对） | 说明 |
|---|---:|---:|---:|---|---|
| GPT-6 Luna | **$0.0011** | **$0.011** | 约 5–15 min | 分钟–小时 | 低价档 |
| Claude Haiku 5.5 | **$0.0011** | **$0.011** | 约 5–15 min | 分钟–小时 | 低价档 |
| DeepSeek V4.1-Flash 谷时 | **$0.0015** | **$0.015** | 约 5–15 min | 约 9 min（4 rho，外推） | 本次由当前 deepseek-flash 会话生成，未走 API；费用仍为 API 估算 |
| GPT-4.1 | $0.0196 | $0.196 | 约 5–15 min | 分钟–小时 | |
| GPT-5 | $0.0198 | $0.198 | 约 5–15 min | 分钟–小时 | |
| GPT-6 Sol | $0.013（实测 5,014 in/308 out） | $0.13 | ≈1.4 min（实测 8.6 s/次） | 约 4 min（4 rho，外推） | 1 次生成；代码合成 |
| Claude Sonnet 5.5 | $0.0226 | $0.226 | 约 5–15 min | 分钟–小时 | |
| Claude Opus 5.5 | $0.0452 | $0.452 | 约 5–15 min | 分钟–小时 | |
| GPT-6 Astra | $0.113 | $1.13 | 约 5–15 min | 分钟–小时 | |
| GPT-4 legacy | $0.204 | $2.04 | 约 5–15 min | 分钟–小时 | 不建议 |
| Qwen3.5-4B 本地（Q4_K_M） | $0 | $0 | ≈1.1 min（稳态 6.3 s/次；含首次加载约 3.7 min） | 约 14 min（4 rho，外推） | 4B 实测；9B 未跑 |

> 生成耗时按单次 30–90 s（API）/ 90–120 s（本地 9B）估、10 次尝试；假设关闭思考，开启则更长，且不含排队/限流等待。本地执行耗时取决于程序是否向量化（分钟–小时）。表 6.5-2 的生成费用与数据规模无关；程序在本地跑全库不花 token，但花计算时间（特征计算/训练/推理）。程序若只是规则，测的是规则归纳；程序若在本地用 pairs_train 训练模型，则是代码合成/AutoML，**不是** LLM 逐对判定，必须分开报告。生成程序需在沙箱中运行：禁止联网、禁止调用 LLM API、禁止读取 test label、禁止复用现有 Full Model；10 次尝试含重试/修复，实际次数和 token 以运行记录为准。

> 本次实测（标注“实测/外推”的行）：GPT-6 Sol 单次 8.6 s、5,014 in/308 out、约 $0.013；Qwen3.5-4B 首次 165.7 s（含 72.4 s 加载与首次预热），重复调用稳态 6.3 s/次；DeepSeek 程序由当前 deepseek-flash 会话生成，未走外部 API。本地执行（A validation+test 全库 2.8199M 对/rho）：GPT-6 Sol 1.9–3.0 s、DeepSeek 3.8–7.9 s、Qwen3.5-4B 8.0–11.1 s；按 60.5M 对、4 rho 线性外推约 3.7/9.4/13.6 min。精度结果与完整说明见 §6.7。

- **低价档可负担**：GPT-6 Luna / Claude Haiku / DeepSeek V4.1-Flash 的 listwise 生产 A+B 为 $75–107；GPT-5 / GPT-6 Sol / Claude Sonnet / Opus 为 $1,079–3,010；GPT-4 legacy 与 GPT-6 Astra 为 $7,524–19,253。
- **本地 8GB 只能部署 Qwen3.5 9B/4B/2B 的 4bit**；DeepSeek V4.1-Flash 是 552B MoE（4bit 仍需 270GB+ 显存），不能本地部署，只能作为 API 基线。
- **全库 benchmark（listwise）**：A 每 query 3,260 个候选时单次约 48.9 万 tokens，B 区县全池 1,134 个约 17.1 万；按 validation+test 的 4 档 rho 估算（A 865 query、B 500+500 子样本），A 约 $181–268、A+B 约 $253–375（Luna / DeepSeek 谷时）；只有 1M 上下文模型能装，且 3,260 路一次判定的质量需先验证。
- **Full Model 参考**：不调用外部 LLM 服务，全库打分在单机上是分钟级、边际成本近 0；两表只比较 LLM 基线，两者的时间/费用不可直接相加。
- **组合预算（生产 listwise，K=100）**：三个低价 API 的 A+B 生产费用约 $258（可并行，约 10 h）；本地 8GB 9B 装不下 listwise，4B 已实测（≈300 h，见上表），2B 生产未测（短名单 benchmark 精度不可用）；本地模型若要保留需更大显存或更小 K。若租 4090，可再测 9B 的 listwise。

### 6.6 Listwise 单次调用的计算示例（示例数值，非模型实测输出）

§6.5 的 listwise 口径是：一个 query 的全部 K 个候选放进同一个 prompt，模型一次返回 K 个概率；之后按同一套 validation 阈值和集合指标。下面用任务 A 的一个真实 test query 走一遍。**模型返回的概率是示例值，不是实测结果**；query 与候选记录来自现有数据。为便于阅读，例子取 K=5；**正式协议是 K=100**（任务A全库 3,260、任务B区县阻断平均 1,134），K=100 时通用估算 prompt 约 15,400 tokens（Qwen3.5-4B 的 tokenizer 实测约 11.5k），计算方式与下面完全一样。

**（1）query 与 top-5 候选（示例用；正式 K=100）**

`query_id = 1680855546638295042`：名称 龙景天都，武隆区 / 凤山街道，地址空，用途 住宅（纯住宅）。top-5 候选（示例用；正式 K=100）取自 Full Model 在 rho=0 下的短名单（生成步骤见 §6.5）：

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

下面只演示算术（取 §5.2 Full Model rho=0 的 TP=455、FP=26、FN=5，**不是 LLM 成绩**）：P = 455/481 = 94.59%，R = 455/460 = 98.91%，F1 = 910/941 = 96.71%。

**（6）成本**

K=5 的这一次调用约 1,095 input + 60 output tokens；K=100 约 15,400 input + 1,000 output。按 §6.5 的价格，GPT-6 Luna 的 K=100 listwise 约 $0.002/query，A+B 生产 36,883 次约 $75。

**（7）工程注意**

- 候选顺序用固定 seed 打乱，避免模型偏爱前面的候选；输出 `id` 映射回 candidate_id；
- 模型漏掉某个 id 或返回重复 id 时按解析失败处理（重试一次或记 0 分），错误率入表；
- 8GB 本地 9B 装不下 1.54 万 tokens；4B 实测可装（24k context）且 K=100 解析成功；2B 已做 3 档短名单 benchmark、精度不可用，生产未测；本地 listwise 作为正式方案仍需更大显存或更小 K；hosted API 方案先做精度与稳定性验证；
- `match` 字段只作辅助，阈值和指标用 `probability`。


### 6.7 LLM 写程序（Code-AutoML）的初步实测（任务A，待复核）

按表 6.5-2 的“输入 schema + 20 个训练样例，输出一段程序”口径，用同一份 prompt 让三个模型分别写 `match_prob(x_train, y_train, x_test)`。程序允许在函数内用 `pairs_train` 训练模型（Code-AutoML），只使用 numpy、lightgbm 和标准库；在任务A的 validation+test 全库（3,260 候选）上按 4 档 rho 分别重训/推理，阈值只由 validation 的 20,000 桶直方图确定，test 只汇报；协议与 §5.2 相同。每个模型最终采用 1 个有效程序，未做 10 次尝试的均值/最好值选择；Qwen3.5-4B 另做一次重复调用用于测速。GPT-6 Sol 首版使用 `LGBMClassifier`，因环境未装 sklearn 未运行，修正提示词后重新生成（首版费用未计入）；DeepSeek 首版同样因 sklearn 不可用改为原生 `lgb.train`（机械改写）。表 6-1 第一块均为修正后的有效程序版本。DeepSeek V4.1-Flash 的程序由当前 deepseek-flash 会话直接生成，未走外部 API。Code-AutoML 任务A 的结果（原表 6.7-1）已并入第 6 章开头的 **表 6-1**（第一块），不再单列；该表的 Full Model 为 §5.2 的全库结果，GPT-6 Sol / DeepSeek / Qwen3.5-4B 为各自生成的程序在全库上的结果。

生成与本地执行实测（A validation+test 全库 2.8199M 对/rho）：
- **GPT-6 Sol**：输入 5,014 tokens（其中 3,328 cached；Provider 额外注入了约 3,465 tokens 的系统消息）、输出 308 tokens，单次 8.6 s；按 $2/$10 约 $0.013/次，10 次约 $0.13、1.4 min。生成程序使用 120 轮、num_leaves=15、max_depth=5、min_data_in_leaf=30、lambda_l2=2.0。
- **Qwen3.5-4B**（本地 Q4_K_M，24k context）：输入 1,683 tokens、输出 329 tokens；首次 165.7 s（含 72.4 s 模型加载与首次预热），重复调用实测 6.3 s/次；10 次约 1.1 min（稳态）或约 3.7 min（含首次加载），电费另计。生成程序使用 500 轮、num_leaves=31、bagging_fraction=0.8。
- **DeepSeek V4.1-Flash**：由当前 deepseek-flash 会话直接生成，未走外部 API，无法独立计量 usage 与费用；表 6.5-2 的 $0.0015 仍是 API 预算估算，不是本次账单。生成程序使用 250 轮、num_leaves=31、learning_rate=0.05。
- **本地执行**：GPT-6 Sol 程序 1.9–3.0 s/rho（4 rho 合计 10.4 s）；DeepSeek 3.8–7.9 s/rho（26.2 s）；Qwen3.5-4B 8.0–11.1 s/rho（38.0 s）。按 60.5M 对、4 rho 线性外推约 3.7 / 9.4 / 13.6 min。

**解读（重要）**：
1. 这是**代码合成**结果，不是 LLM 直接逐对判定。获胜的 GPT-6 Sol 实际写出的是一个 LightGBM 程序，推理者是 GBDT，不是 LLM 本身；不能据此声称“GPT-6 Sol 的直接判定更强”。
2. GPT-6 Sol 写出的程序在 rho=0.3 / 0.6 / 1.0 上分别比 Full Model 高 2.82 / 5.06 / 10.65 个 F1 点，rho=0 持平；一个合理解释是 Full Model 在名称遮蔽下正则不足/过拟合，而 LLM 选出的更浅、更少叶子、带 L2 的 GBDT 更稳。这使“LLM 写程序”成为一个必须单独报告的强基线，也提示可以把该程序的超参数拿回主 Full Model 做复核；复核前不替换主模型。
3. DeepSeek 程序在 rho=0 略高、高遮蔽更差；Qwen3.5-4B 程序高遮蔽明显更差，说明“LLM 写程序”不是自动稳定增益。
4. 本次每模型只有 1 次生成、只有任务A、没有 10 次尝试的均值/最好值、没有 B 任务；这些数字是**初步结果**，需重复实验和 B 任务验证后再写入结论。
5. 本节只回答“LLM 能不能写出一个强程序”，不回答“LLM 直接逐对判定是否更强”；赛道一的 API/小模型直接打分精度尚未按全库协议运行，§6.5 目前只有成本与 Qwen3.5-4B 的测速。

## 7 任务B实验：主对比与消融

### 7.1 设置

任务 B 复用任务 A 的六步流程、16 维基础特征、LightGBM 参数、validation 直方图阈值和集合指标，按 B 的数据形态做三处适配：

1. **候选池改为区县阻断**：每个 test query 只对同区县的奥格记录打分，平均 1,134 条/query。B 的金标准是 28,101 行 1:1 配对，两侧区县 100% 同值，因此区县阻断的候选召回率按构造为 100%。以下指标是“区内候选池”条件指标，不是 28,101 × 28,101 全库指标。
2. **B 没有独立小区名**：`name` 取完整房屋地址，`address` 留空，`address_similarity` 恒 0；这与 A 查询侧没有地址列、`address` 恒空的结构一致。
3. **主表 Full Model 使用 22 维**：源表 16 个维度 + 6 个计算维度（计算维度与 A 相同：`poi_distance_m`、4 个距离分档、`admin_center_distance_m`）。A 是源表 10 + 6 计算 = 16 维；两个任务各自使用本任务可用的源表字段，这是 B 的主协议。

数据与划分：28,101 条 gold；同址簇 27,147 个（393 组同址记录整簇切，防止同址跨 split 泄漏）；train / validation / test = 19,720 / 4,206 / 4,175；成对资产 78,880 / 16,824 / 16,700。rho ∈ {0, 0.3, 0.6, 1.0}，实体级 seed=42，split seed=13；阈值只由 validation 的 20,000 桶直方图确定，test 只汇报。评估为 4,175 个 test query × 平均 1,134 个候选，pair-level micro P / R / F1。

### 7.2 主对比

每格为 pair-level（micro）Precision / Recall / F1（%）。

| 方法 | rho=0 P/R/F1 | rho=0.3 P/R/F1 | rho=0.6 P/R/F1 | rho=1.0 P/R/F1 |
|---|---:|---:|---:|---:|
| **Full Model + structure** | 92.67 / 99.04 / **95.75** | 60.46 / 69.37 / **64.61** | 37.95 / 58.04 / **45.89** | 31.93 / 49.87 / **38.93** |
| 主字段精确匹配 | 83.04 / 100.00 / 90.73 | 83.07 / 48.29 / 61.07 | 81.62 / 15.64 / 26.25 | 0.00 / 0.00 / 0.00 |
| Fellegi-Sunter | 84.19 / 97.68 / 90.43 | 83.99 / 47.23 / 60.46 | 81.62 / 15.64 / 26.25 | 0.92 / 97.68 / 1.83 |
| BM25F | 17.42 / 54.28 / 26.38 | 18.04 / 30.13 / 22.57 | 17.83 / 13.37 / 15.28 | 2.87 / 0.77 / 1.21 |
| BGE-M3 | 84.15 / 97.68 / 90.41 | 5.59 / 55.83 / 10.16 | 1.28 / 49.84 / 2.49 | 0.92 / 97.68 / 1.83 |

rho=1.0 时规则基线的名称列全为 0、validation 分数只有一个桶，阈值取 `+inf`，输出空集（F1 0）；Fellegi-Sunter 仍可依靠区县/街道/类型工作（P 0.92、R 97.68、F1 1.83）；该档比较以 F1 为准。BM25F / BGE-M3 只使用名称、地址、区县、街道、类型字段，不使用 POI 或结构特征。

### 7.3 消融

**表 7.3 消融（每格：F1 / 覆盖率 / 正例命中率，%）**

覆盖率 = 有非空预测的 test query 比例；正例命中率 = 至少返回一个正确候选的正例 query 比例；两者都越高越好。

| 消融设置 | rho=0 | rho=0.3 | rho=0.6 | rho=1.0 |
|---|---:|---:|---:|---:|
| **Full Model + structure** | 95.75 / 99.07 / 99.04 | 64.61 / 70.35 / 69.37 | 45.89 / 60.31 / 58.04 | 38.93 / 72.41 / 49.87 |
| E1 remove admin center | 95.75 / 99.07 / 99.04 | 64.61 / 70.35 / 69.37 | 45.89 / 60.31 / 58.04 | 38.93 / 72.41 / 49.87 |
| E2 remove POI | 95.79 / 99.83 / 99.83 | 63.31 / 49.13 / 48.24 | 26.64 / 16.19 / 15.59 | 25.29 / 98.49 / 98.49 |
| E3 去 LightGBM（主字段精确匹配） | 90.73 / 100.00 / 100.00 | 61.07 / 49.99 / 48.29 | 26.25 / 17.29 / 15.64 | 0.00 / 0.00 / 0.00 |
| E4a remove structure | 91.39 / 97.68 / 97.68 | 60.91 / 48.48 / 47.23 | 26.27 / 16.84 / 15.57 | 21.39 / 72.41 / 72.41 |


- **结构特征是 B 的主增量**：去掉 6 个结构匹配特征（E4a）后，F1 在 rho=0 / 0.3 / 0.6 / 1.0 分别下降 **4.36 / 3.70 / 19.62 / 17.54** 个百分点；覆盖率同时从 99.07% / 70.35% / 60.31% / 72.41% 变为 97.68% / 48.48% / 16.84% / 72.41%。rho=1.0 时覆盖率相同但 F1 低 17.54 个点，说明这一档的损失主要是排序/精度，不是拒识。任务B的“结构特征”指的是 B 源表里专门独有的 6 个房屋结构字段(建成年份/层数/管理单位/建设单位/所属单位/业务状态) ，进行完全匹配计算得到的。
- 其他同5.3



### 7.4 与任务 A 的差异

- A 的 rho=0 Full Model 为 96.71、最强基线 FS 为 96.60；B 的 22 维 Full Model 为 95.75，比 A 低 0.96 个点；B 的最强非学习对照为精确匹配 90.73、FS 90.43、BGE 90.41。自然条件下 B 略难：393 组同址记录、且完整地址前缀被同区候选共享。
- B 的 BM25F / BGE-M3 明显弱于 A：B 的 `name` 是完整房屋地址，区县/街道前缀被同区同街候选共享，词法/稠密文本分数被前缀稀释；A 的 `name` 是小区名，区分度高。这是数据形态差异，不是实现差异。
- B 的候选池是区县阻断，A 是全库；B 的指标不能与 A 直接比较绝对高低，只能在同一协议内比较方法。

### 7.5 限制与口径

1. **候选池条件指标**：B 的每个 query 只对同区县候选打分，跨区县候选被阻断；金标准 100% 同区县，因此召回率按构造为 100%，但不能外推为 28,101² 全库结果。
2. **POI 是地址派生量**：B 的坐标来源、地址遮蔽下的泄漏边界与 E2 的解释见 §2.2.3；E2 的差异不能当作纯地理证据。
3. **BM25F / BGE 的弱表现是基线口径问题**：基线只使用文本字段，B 的完整地址前缀降低了文本区分度；若给基线使用去掉区县/街道前缀的地址后缀，结果会变强，但会偏离 A 的 `name=主字段` 口径。

### 7.6 复现命令与产物

```text
py code/run_pipeline.py --config configs/task_b.yaml --stages assets
py code/run_pipeline.py --config configs/task_b.yaml --stages all

py code/merge_b_results.py
```

任务 B 的数据源、区县阻断候选池、22 维 schema、5 个模型配置（1 个规则 + 4 个学习）、遮蔽比例、阈值和输出目录全部在 `configs/task_b.yaml`。

产物：`code/b_assets_v1/`（split manifest、pairs_train/validation/test、feature manifest）；`code/b_results_v2/`（22 维主表、消融、`b_main_comparison.csv`、`b_ablation.csv`、`b_full_candidate_comparison_all.csv`、query sets 与 `VERIFY.txt`）；`code/b_baseline_results/`（三个基线）；`数据/任务B外源数据/`（B 的 POI 与行政区划资产）。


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
| `er/features.py`、`er/training_data.py` | 统一记录视图编码器（`pair_features` / `encode_row` / `encode_pair`、16/22 维、特征组开关）；A 的成对特征与分层负例 |
| `er/experiments.py`、`er/lightgbm_model.py` | 成对模型、阈值与 LightGBM |
| `er/full_data.py` | 旧版全库数据加载（兼容） |
| `er/full_library.py` | 兼容层：向 `analyze_thresholds` / `run_ditto_geo` 转出 `er.eval` 辅助 |
| `er/baselines_classic.py` | Fellegi-Sunter、BM25F 基线 |
| `er/baselines_neural.py` | BGE-M3 基线 |
| `code/run_ditto_geo.py` | Ditto 输入注入 POI/行政地理证据的重训实验（表 6-1） |
| `er/model.py`、`er/output.py` | 小样本基线打分与集合输出 |
| `code/external/` | 外源资产重建：行政区划补全、区划表生成、复核清单、资产合并与命中率评估 |
| `code/er/b_data.py` | 任务 B 数据适配：合并表读取、gold、同址簇 split、22 维成对特征 |
| `code/build_b_assets.py` | 任务 B 实验资产生成（split / pairs / feature manifest） |
| `code/merge_b_results.py` | 任务 B 主对比 / 消融表合并 |
| `code/external/build_b_poi.py` | 任务 B 外源 POI 资产构建（征收处 / 奥格两侧地址地理编码） |
| `数据/任务B外源数据/` | 任务 B 外源 POI 与行政区划资产（§7） |
| `tests/` | 32 项回归测试 |


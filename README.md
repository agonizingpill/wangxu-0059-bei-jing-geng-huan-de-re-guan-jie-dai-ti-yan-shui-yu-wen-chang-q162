# 备井 · 更换地热馆接待体验水浴温场区

桦泉体验馆接待组有一名审批员和三名仪表技师。过去在 `桦泉二区分区换装.csv` 中拼接手持表测次与隔板回执。单次测点容易忽略过渡档，不同深度读数可能混比，现场隔断串流却被误记已就绪。备井保存仪器校准、同高时序、两侧隔板独立见证及分区准备单。演练使用相对测量基线的合成偏差和虚拟分区。

## 启动

```bash
cp .env.example .env
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
curl -fsS http://localhost:18638/health
```

Nginx 18638、FastAPI 19638、PostgreSQL 18138，另有 Python worker 和 Redis 心跳。OpenAPI 在 `/openapi.json`。应用逻辑位于 `backend/domain/`，表约束在 `backend/migrations/`。本机装 requirements，设置 `DATABASE_URL`、`REDIS_URL`、`PROJECT_ID`、`JWT_SECRET`，启动 `uvicorn main:app`、`python -m core.queue_worker`。MIT License。

以 `/auth/login` 获取 JWT Bearer。主管 `admin / admin-wangxu-demo` 建实物台账、记录合格标定及签备妥单，技师 `operator / operator-wangxu-demo` 录测次和隔板，观察员 `viewer / viewer-wangxu-demo` 查证据。种子有二区、两种手持标定、12 个已校参考曲线。

## 演练

1. 08:30 确认 `ZONE-BIRCH` 的两扇隔板 `PANEL-B-A`、`PANEL-B-B`。
2. 08:45 用 `PROBE-AAA` 与 `PROBE-BBB` 按相同高度每五秒录一次偏差。
3. 09:00 worker 拟合历史高斯双态模型，识别过渡到稳定的时间点。
4. 09:15 有异高测次退回，有过渡尾段的测次暂缓。
5. 09:30 核对实物隔板和跨流水核查结果，串流存在不能办理。
6. 10:00 在同一测次补录隔板更新证据，确认两标与正式测次相符。
7. 10:15 主管核对是否为独立人员，受理最后稳定档与隔板无串流后签备妥单。

模型使用校准后两读值绝对偏差的均值。训练时用对数域前向后向递推进行两状态 Baum–Welch，最小方差约束与转移平滑，Viterbi 解码。低均值命名为 `steady`，其余为 `transition`。声明要求尾部四点以上稳定、指定四点双表误差在演练阈内、探头相差不超过 2 cm、最新隔板证据显示无串流。状态和证据定义于 `gaussian_hmm.py`、`decodes.py`、`release.py` 和各迁移。

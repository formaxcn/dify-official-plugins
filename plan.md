# Rerank Endpoint score_threshold 验证失败修复方案

## 问题描述

在 plugins 侧新增转发 rerank 模型的 endpoint 时，保存失败，报错：

```
core.plugin.impl.exc.PluginDaemonBadRequestError: req_id: e4e93a069e
PluginDaemonBadRequestError: failed to validate settings: setting rerank is missing score_threshold
```

## 根因分析

### 错误链路

1. **前端**选择 rerank 模型时，只传递 `{ provider, model, model_type }`，不附加 `score_threshold` 和 `top_n`
2. **dify API** 透传 settings 到 plugin daemon
3. **plugin daemon** 在 `ValidateProviderConfigs` 中强制要求 rerank scope 必须包含 `score_threshold` 和 `top_n`，缺失即报错

### 关键矛盾

运行时调用链中 `score_threshold` 和 `top_n` **本来就是可选的**：

- dify API 的 `invoke_rerank` 签名中它们是 `Optional` / 默认值参数
- plugin daemon 的 `InvokeRerankSchema` 中它们**没有** `validate:"required"`
- 官方插件 `oaicompat_dify_model/endpoints/rerank.py` 运行时自己处理了默认值（`score_threshold=0.0, top_n=10`）

**但 endpoint settings 验证却把它们当必填，这是不一致的。**

### 各 scope 验证要求对比

| Scope | 必填字段 | 前端是否自动附加 |
|-------|---------|----------------|
| `llm` | provider, model, model_type | 是 |
| `text-embedding` | provider, model, model_type | 是 |
| **rerank** | provider, model, model_type, **score_threshold**, **top_n** | **否**（缺少后两项） |
| `tts` | provider, model, model_type, **voice** | 否（但 TTS 有专门的参数面板） |
| `vision` | provider, model, model_type, **completion_params** | 是（LLM 选择时自动附加） |

## 修复方案

### 方案 A：修改 plugin daemon 验证逻辑（推荐）

将 rerank scope 的 `score_threshold` 和 `top_n` 从必填改为可选，与运行时行为保持一致。

**改动文件**：`dify-plugin-daemon/pkg/entities/plugin_entities/config.go` 第 399-406 行

```go
// 改前：
case string(MODEL_CONFIG_SCOPE_RERANK):
    // score_threshold, top_n
    if _, ok := m["score_threshold"]; !ok {
        return errors.New("setting " + config_name + " is missing score_threshold")
    }
    if _, ok := m["top_n"]; !ok {
        return errors.New("setting " + config_name + " is missing top_n")
    }

// 改后：
case string(MODEL_CONFIG_SCOPE_RERANK):
    // score_threshold and top_n are optional at settings time,
    // they have sensible defaults when invoking rerank
    if v, ok := m["score_threshold"]; ok {
        if _, ok := v.(float64); !ok {
            return errors.New("setting " + config_name + " score_threshold must be a number")
        }
    }
    if v, ok := m["top_n"]; ok {
        if _, ok := v.(float64); !ok {
            return errors.New("setting " + config_name + " top_n must be a number")
        }
    }
```

**优点**：
- 改动最小，一处修改
- 逻辑自洽（运行时本就可选）
- 与 LLM scope 处理方式一致（LLM scope 也不强制 `completion_params`，直接 `do nothing`）

**缺点**：无

### 方案 B：前端补默认值（备选）

修改 `dify/web/app/components/plugins/plugin-detail-panel/model-selector/index.tsx`，在选择 rerank 模型时自动附加默认值：

```typescript
...(model_type === ModelTypeEnum.rerank
  ? { score_threshold: 0.0, top_n: 10 }
  : {}),
```

**优点**：不改 daemon 验证逻辑
**缺点**：endpoint 配置时硬编码默认值不合理，`score_threshold` 应该是调用时由业务决定的

## 本地 Docker 测试 SOP

### 环境要求

| 项目 | 要求 | 说明 |
|------|------|------|
| Docker | 已安装 | 用于构建镜像和运行服务 |
| Go | 不需要 | Dockerfile 是多阶段构建，Go 编译在容器内完成 |

### Step 1：修改 plugin daemon 代码

编辑 `dify-plugin-daemon/pkg/entities/plugin_entities/config.go` 第 399-406 行，按方案 A 修改。

### Step 2：构建 Docker 镜像

```powershell
cd D:\Github\difys\dify-plugin-daemon
docker build -f docker/local.dockerfile -t langgenius/dify-plugin-daemon:0.6.0-local .
```

- 多阶段构建，Go 编译在容器内完成，不需要本地安装 Go
- 国内网络可能需要取消 Dockerfile 中 `GOPROXY` 的注释（第 13 行）：`ENV GOPROXY=https://goproxy.cn,direct`
- 构建时间约 5-10 分钟（首次），后续有缓存会快很多

### Step 3：启动 dify 环境

```powershell
cd D:\Github\difys\dify\docker
docker compose up -d
```

如果只想重启 plugin_daemon（其他服务已经在跑）：

```powershell
docker compose up -d plugin_daemon
```

### Step 4：验证

1. 打开 dify 界面
2. 安装/配置使用 rerank 模型的 endpoint 插件（如 oaicompat_dify_model）
3. 选择 rerank 模型后保存 endpoint
4. **预期结果**：不再报 `missing score_threshold` 错误，保存成功

### Step 5：恢复（可选）

如果想恢复官方镜像：

```powershell
docker pull langgenius/dify-plugin-daemon:0.6.0-local
docker compose up -d plugin_daemon
```

## 涉及的关键文件清单

| 项目 | 文件路径 | 作用 |
|------|---------|------|
| **dify-plugin-daemon** | `pkg/entities/plugin_entities/config.go` (第 399-406 行) | **错误根源**：rerank scope 强制要求 score_threshold 和 top_n |
| **dify-plugin-daemon** | `internal/service/setup_endpoint.go` (第 55-56, 227-228 行) | 调用 ValidateProviderConfigs 并返回错误 |
| **dify-plugin-daemon** | `pkg/entities/requests/model.go` (第 48-53 行) | InvokeRerankSchema 中 score_threshold/top_n 无 required 验证 |
| **dify** | `api/core/plugin/impl/model.py` (第 367-411 行) | invoke_rerank 中 score_threshold/top_n 为可选参数 |
| **dify** | `api/core/plugin/impl/model_runtime.py` (第 486-509 行) | PluginModelRuntime.invoke_rerank 透传可选参数 |
| **dify** | `api/core/plugin/impl/endpoint.py` | PluginEndpointClient 透传 settings 到 plugin daemon |
| **dify (web)** | `app/components/plugins/plugin-detail-panel/model-selector/index.tsx` (第 118-156 行) | 前端缺陷：选择 rerank 模型时不附加 score_threshold/top_n |
| **dify-official-plugins** | `extensions/oaicompat_dify_model/group/oaicompat_dify_model.yaml` | 定义了 `scope: rerank` 的 model-selector |
| **dify-official-plugins** | `extensions/oaicompat_dify_model/endpoints/rerank.py` | 运行时自己处理 score_threshold/top_n 默认值 |

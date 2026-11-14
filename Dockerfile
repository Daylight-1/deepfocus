# 底座：带 Python 3.12 的精简 Linux（走 DaoCloud 源，Docker Hub 拉不动）
FROM docker.m.daocloud.io/library/python:3.12-slim
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ENV UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple

# 容器里的工作目录，后面的路径都相对它
WORKDIR /app

# 先只拷依赖清单并安装——这样代码改动不会触发重装依赖，构建快
COPY pyproject.toml uv.lock ./
RUN pip install uv && uv sync --frozen

# 再拷代码和配置
COPY src ./src
COPY alembic.ini run.py ./
COPY migrations ./migrations
# 前端构建产物也进镜像（main.py 的 mount 找的是 web/dist）
COPY web/dist ./web/dist

EXPOSE 8000
# ⭐ 容器里必须监听 0.0.0.0（所有网卡）；绑 127.0.0.1 的话端口映射进来的流量没人接
CMD ["uv", "run", "uvicorn", "deepfocus.main:app", "--host", "0.0.0.0", "--port", "8000"]

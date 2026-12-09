import logging

from sqlalchemy.ext.asyncio import AsyncSession

from deepfocus.agent.runtime import runtime
from deepfocus.core.exceptions import InvalidInput, SpaceExists, SpaceNotFound
from deepfocus.models import Space
from deepfocus.repositories import conversation_repo, space_repo

logger = logging.getLogger(__name__)

# 默认空间：老数据回填 / 没指定空间时的落脚点。用户可以改名（当前没有改名接口，但名字是唯一标识）。
# 2026-11-30：从「未分类」改名「默认空间」——和科目里的虚拟桶「未分类」撞名，界面上分不清两层。
DEFAULT_SPACE_NAME = "默认空间"
# 兼容旧库：迁移会把旧行改成新名字；万一迁移没跑/撞名没改成，这里按旧名兜底，避免又建一个默认空间。
LEGACY_DEFAULT_SPACE_NAME = "未分类"


def _is_default_space(space: Space) -> bool:
    return space.name in (DEFAULT_SPACE_NAME, LEGACY_DEFAULT_SPACE_NAME)


async def ensure_default_space(db: AsyncSession, user_id: int) -> Space:
    """取用户的默认空间（没有就建）。只 flush，不 commit —— 事务归调用方。

    先按新名字找，找不到再按旧名字找（迁移前的数据）；都没有才建。
    """
    space = await space_repo.get_by_name(db, user_id, DEFAULT_SPACE_NAME)
    if space is None:
        space = await space_repo.get_by_name(db, user_id, LEGACY_DEFAULT_SPACE_NAME)
    if space is None:
        space = await space_repo.create(db, user_id, DEFAULT_SPACE_NAME)
    return space


async def list_spaces(db,user_id):
    return await space_repo.list_by_user(db, user_id)

async def create_space(db:AsyncSession,user_id:int,name:str) ->Space:
    existing = await space_repo.get_by_name(db, user_id, name)
    if existing:
        raise SpaceExists(f"空间 「{name}」 已存在")
    space = await space_repo.create(db, user_id, name)
    await db.commit()
    return space

async def delete_space(db:AsyncSession,user_id:int,space_id:int) -> None:
    space = await space_repo.get_by_id(db, user_id, space_id)
    if not space:
        raise SpaceNotFound(f"空间「{space_id}」不存在")
    # 默认空间是"未分类内容"的落点：删了会一次性清空所有没归空间的数据（2026-11-29）
    if _is_default_space(space):
        raise InvalidInput(f"「{space.name}」是默认空间，不能删除")
    # ⚠️ 2026-12-09：删空间走的是 DB 级联（会话行、文档行都会没），
    # 但**checkpoint thread 和 uploads/ 下的原文件不在数据库里**，级联管不到它们。
    # 先收集 thread_id / 文件，再删行，最后清外部资源（删失败只记日志，不回滚已删的空间）。
    threads = [
        c.thread_id
        for c in await conversation_repo.list_by_space(db, space_id)
        if getattr(c, "thread_id", None)
    ]
    await space_repo.delete(db, space)
    await db.commit()
    await _purge_external_artifacts(threads, space_id)
    return None


async def _purge_external_artifacts(threads: list[str], space_id: int) -> None:
    """清掉不属于数据库的资源：checkpoint 线程 + 上传目录里该空间的原文件。"""
    checkpointer = runtime.checkpointer
    for thread_id in threads:
        if checkpointer is None:
            break
        try:
            await checkpointer.adelete_thread(str(thread_id))
        except Exception:  # noqa: BLE001
            logger.warning("删除空间时清理 checkpoint 失败 thread=%s", thread_id, exc_info=True)
    # uploads 的文件名是 `{space_id}_{hash}{suffix}`（见 document_service._upload_path）
    # ⚠️ 延迟导入：document_service 反向依赖本模块的 `ensure_default_space`，顶层导入会循环。
    from deepfocus.services.document_service import UPLOAD_DIR

    try:
        for path in UPLOAD_DIR.glob(f"{space_id}_*"):
            path.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        logger.warning("删除空间时清理上传文件失败 space=%s", space_id, exc_info=True)


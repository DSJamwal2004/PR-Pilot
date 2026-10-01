"""Repositories API router."""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from prpilot.core.errors import RepositoryNotFoundError
from prpilot.db.repositories.repository_repository import RepositoryRepository
from prpilot.db.session import get_db_session
from prpilot.schemas.repository import RepositoryResponse

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.get(
    "/installations/{installation_id}",
    response_model=list[RepositoryResponse],
    summary="List repositories for an installation",
    description="Retrieve all tracked repositories for a GitHub App installation ID.",
)
async def list_repositories_by_installation(
    installation_id: int,
    session: AsyncSession = Depends(get_db_session),
) -> list[RepositoryResponse]:
    """List active repositories associated with a GitHub App installation."""
    repo_repo = RepositoryRepository(session)
    repos = await repo_repo.list_by_installation(installation_id)
    return [RepositoryResponse.model_validate(r) for r in repos]


@router.get(
    "/{owner}/{repo}",
    response_model=RepositoryResponse,
    summary="Get repository metadata",
    description="Retrieve metadata for a tracked repository by owner and name.",
)
async def get_repository(
    owner: str,
    repo: str,
    session: AsyncSession = Depends(get_db_session),
) -> RepositoryResponse:
    """Get metadata for a repository."""
    repo_repo = RepositoryRepository(session)
    full_name = f"{owner}/{repo}"
    repository = await repo_repo.get_by_full_name(full_name)
    if not repository:
        raise RepositoryNotFoundError(
            f"Repository '{full_name}' was not found.",
            {"full_name": full_name},
        )
    return RepositoryResponse.model_validate(repository)

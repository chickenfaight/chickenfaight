from typing import Optional
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from app.repositories.rating import RatingRepository
from app.models import Rating
from app.services.leagues import MIN_WIN_GAIN, k_factor

class RatingService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repository = RatingRepository(self.session)

    async def get_rating(self, user_id: uuid.UUID, ladder_id: uuid.UUID) -> Optional[Rating]:
        return await self.repository.get_rating(user_id, ladder_id)

    async def update_rating(self, user_id: uuid.UUID, ladder_id: uuid.UUID, new_elo: int) -> Rating:
        return await self.repository.update_rating(user_id, ladder_id, new_elo)

    async def calculate_and_update_elo(
        self, user_id: uuid.UUID, ladder_id: uuid.UUID, opponent_elo: int, result: str,
        *, ensure_decisive_change: bool = False,
    ) -> Rating:
        """
        Calculates and updates Elo.
        result: 'win' (1.0), 'loss' (0.0), or 'draw' (0.5)
        """
        user_rating = await self.repository.get_or_create_rating(user_id, ladder_id)

        expected_score = 1 / (1 + 10 ** ((opponent_elo - user_rating.elo) / 400))
        actual_score = 1.0 if result == "win" else (0.5 if result == "draw" else 0.0)

        # Placement matches move Elo faster (app/services/leagues.py).
        k = k_factor(user_rating.games_played)
        new_elo = round(user_rating.elo + k * (actual_score - expected_score))
        if result == "win":
            new_elo = max(new_elo, user_rating.elo + MIN_WIN_GAIN)
        if ensure_decisive_change and new_elo == user_rating.elo and result in ("win", "loss"):
            new_elo += 1 if result == "win" else -1

        user_rating.elo = new_elo
        user_rating.games_played += 1
        if result == "win":
            user_rating.wins += 1
        elif result == "loss":
            user_rating.losses += 1
        return user_rating

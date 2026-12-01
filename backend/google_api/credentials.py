from google.oauth2.credentials import Credentials

from ..config import settings
from ..db import SessionLocal
from ..models import UserToken


def credentials_for(user):
    email = user.email

    class StoredCredentials(Credentials):
        def refresh(self, request):
            previous_expiry = self.expiry
            super().refresh(request)
            with SessionLocal.begin() as db:
                db.query(UserToken).filter_by(email=email, expiry=previous_expiry).update(
                    {
                        UserToken.access_token: self.token,
                        UserToken.refresh_token: self.refresh_token,
                        UserToken.expiry: self.expiry,
                    },
                    synchronize_session=False,
                )

    return StoredCredentials(
        token=user.access_token,
        refresh_token=user.refresh_token,
        token_uri=user.token_uri,
        client_id=user.client_id,
        client_secret=settings.GOOGLE_CLIENT_SECRET,
        expiry=user.expiry,
        scopes=user.scopes.split() if user.scopes else None,
    )

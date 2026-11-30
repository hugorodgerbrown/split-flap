"""FactoryBoy factories for every model. Always call them with ``.create()``."""

import hashlib
from datetime import timedelta

import factory
from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.accounts.models import (
    Passkey,
    ReviewerAccount,
    SignInRequest,
    email_key,
    kept_email,
    mask_email,
    username_for,
)
from apps.boards.models import Board, Display, GitHubFeed
from apps.notes.models import Note
from apps.pairing.models import TVPairing


class UserFactory(factory.django.DjangoModelFactory):
    """An account as sign-in makes one for ``address``: keyed, masked, no password."""

    class Meta:
        """Factory metadata."""

        model = get_user_model()
        django_get_or_create = ("username",)

    class Params:
        """The address the account signs in with; stored only as sign-in would."""

        address = factory.Sequence(lambda n: f"user{n}@example.com")

    username = factory.LazyAttribute(lambda o: username_for(o.address))
    email = factory.LazyAttribute(lambda o: kept_email(o.address))
    masked_email = factory.LazyAttribute(lambda o: mask_email(o.address))
    password = factory.django.Password(None)


class SignInRequestFactory(factory.django.DjangoModelFactory):
    """A live sign-in request. Use ``apps.accounts.sign_in.issue`` to get its token and code."""

    class Meta:
        """Factory metadata."""

        model = SignInRequest

    class Params:
        """The address the request was sent to; stored only as ``sign_in.issue`` would."""

        address = factory.Sequence(lambda n: f"signin{n}@example.com")

    email_key = factory.LazyAttribute(lambda o: email_key(o.address))
    masked_email = factory.LazyAttribute(lambda o: mask_email(o.address))
    email = factory.LazyAttribute(lambda o: kept_email(o.address))
    token_hash = factory.Sequence(lambda n: f"{n:064x}")
    code_hash = "0" * 64
    expires_at = factory.LazyFunction(lambda: timezone.now() + timedelta(minutes=15))


class PasskeyFactory(factory.django.DjangoModelFactory):
    """A saved passkey (its key is a placeholder: it can't verify a real ceremony)."""

    class Meta:
        """Factory metadata."""

        model = Passkey

    user = factory.SubFactory(UserFactory)
    credential_id = factory.Sequence(lambda n: f"credential-{n}")
    public_key = b"not-a-real-key"
    name = "Passkey on iPhone"


class ReviewerAccountFactory(factory.django.DjangoModelFactory):
    """A reviewer account; its code is made on save."""

    class Meta:
        """Factory metadata."""

        model = ReviewerAccount

    email = factory.Sequence(lambda n: f"reviewer{n}@example.com")


class NoteFactory(factory.django.DjangoModelFactory):
    """A note written now."""

    class Meta:
        """Factory metadata."""

        model = Note

    owner = factory.SubFactory(UserFactory)
    text = factory.Faker("sentence")
    written_at = factory.LazyFunction(timezone.now)


class DisplayFactory(factory.django.DjangoModelFactory):
    """A display with no boards; use ``apps.boards.services.display_for`` for a full one."""

    class Meta:
        """Factory metadata."""

        model = Display

    owner = factory.SubFactory(UserFactory)


class BoardFactory(factory.django.DjangoModelFactory):
    """A named board on a new display."""

    class Meta:
        """Factory metadata."""

        model = Board

    display = factory.SubFactory(DisplayFactory)
    name = factory.Sequence(lambda n: f"Board {n}")


class GitHubFeedFactory(factory.django.DjangoModelFactory):
    """A board fed by GitHub, before its Action's first snapshot; its token is ``token-<n>``."""

    class Meta:
        """Factory metadata."""

        model = GitHubFeed

    board = factory.SubFactory(BoardFactory)
    token_hash = factory.Sequence(lambda n: hashlib.sha256(f"token-{n}".encode()).hexdigest())


class TVPairingFactory(factory.django.DjangoModelFactory):
    """A pairing waiting for its code; use ``apps.pairing.services.start`` for the secrets."""

    class Meta:
        """Factory metadata."""

        model = TVPairing

    token_hash = factory.Sequence(lambda n: f"{n:064x}")
    code_hash = factory.Sequence(lambda n: f"{n:064x}")
    expires_at = factory.LazyFunction(lambda: timezone.now() + timedelta(minutes=10))

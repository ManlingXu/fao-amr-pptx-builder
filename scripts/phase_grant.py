"""Initialize a protected operator key or sign the staging planning and card phase once."""
from presentation_search.acceptance_evaluation import RELEASE, public_bytes
from presentation_search.phase_evaluation import CARD_MANIFEST, PUBLIC_KEY, challenge_bytes
from scripts.acceptance_grant import init_key, main, sign_validated


def sign_once(challenge, signer_path, *, receipt=RELEASE / "receipt.json", public_key=PUBLIC_KEY,
              manifest=CARD_MANIFEST):
    message = challenge_bytes(challenge, receipt, public_bytes(public_key), manifest)
    return sign_validated(challenge, message, signer_path, public_key)


if __name__ == "__main__":
    main(sign_once)

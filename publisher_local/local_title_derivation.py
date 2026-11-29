"""Explicit local title derivations; this module never contacts or queues a publisher."""
from __future__ import annotations
import hashlib
import re
import unicodedata


def derive_local_title(original_digest, approved_title, *, approved=False):
    """Create a local draft title derived only from an explicitly approved title."""
    digest=str(original_digest or '').strip().lower()
    if not re.fullmatch(r'[0-9a-f]{64}',digest):
        raise ValueError('Original media digest must be a SHA-256 hex digest.')
    if approved is not True:
        raise ValueError('An explicitly approved title is required.')
    original=unicodedata.normalize('NFKC',str(approved_title or ''))
    original=' '.join(original.split())
    if not original or len(original)>200:
        raise ValueError('Approved title must contain 1 to 200 characters.')
    derived=original.rstrip(' .!?;:')
    if not derived:
        raise ValueError('Approved title has no usable text.')
    key=hashlib.sha256((digest+'\0'+original).encode('utf-8')).hexdigest()
    return {'id':key,'original_digest':digest,'approved_title':original,
            'derived_title':derived,'state':'DRAFT','publishable':False,
            'source':'local_post_gemini'}

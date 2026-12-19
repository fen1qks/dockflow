import logging
import re

from django.db import Error
from psycopg2 import errorcodes
from rest_framework.response import Response
from rest_framework.views import exception_handler

log = logging.getLogger('dockflow')
TRANSLATIONS = [
    (r'limit of trucks \((\d+)\)', r'This hour is full (limit \1 trucks)'),
    (r'outside the opening hours', 'The slot is outside the centre opening hours'),
    (r'No free dock in the slot', 'No free dock in this slot'),
    (r'No access to the data of another', 'You cannot act for another carrier'),
    (r'A delay can only be reported', 'A delay can only be reported before arrival'),
    (r'No free slot within', 'No free slot within 2 days'),
    (r'The dock is occupied', 'The dock is occupied at that time'),
    (r'Refrigerated goods', 'Refrigerated goods need a cold dock'),
    (r'The dock cannot be changed', 'The dock can no longer be changed'),
    (r'Unknown carrier', 'Unknown carrier'),
]
CODES = {
    errorcodes.INSUFFICIENT_PRIVILEGE: (403, 'Not allowed for your role'),
    errorcodes.EXCLUSION_VIOLATION: (409, 'The dock has just been taken, choose another slot'),
    errorcodes.UNIQUE_VIOLATION: (409, 'This record already exists'),
    errorcodes.CHECK_VIOLATION: (400, 'Value out of allowed range'),
    errorcodes.FOREIGN_KEY_VIOLATION: (400, 'Unknown reference'),
}


def handle(exc, context):
    if isinstance(exc, Error) and exc.__cause__ is not None:
        code = getattr(exc.__cause__, 'pgcode', None)
        text = getattr(getattr(exc.__cause__, 'diag', None), 'message_primary', '') or ''
        if code == errorcodes.RAISE_EXCEPTION:
            for template, english in TRANSLATIONS:
                m = re.search(template, text)
                if m:
                    return Response({'detail': m.expand(english)}, status=409)
            return Response({'detail': text}, status=409)
        if code in CODES:
            status, label = CODES[code]
            log.warning('database refused %s: %s', code, text)
            return Response({'detail': label}, status=status)
    return exception_handler(exc, context)

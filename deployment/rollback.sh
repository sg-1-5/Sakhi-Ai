#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE}"
echo 'Stop public traffic. Restore the previous reviewed application checkout and its matching images.'
echo 'Check migration compatibility; use deployment/restore.sh with a separate isolated project and a new _restore database.'
echo 'No database downgrade or restore is performed automatically.'

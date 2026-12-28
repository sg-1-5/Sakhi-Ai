#!/bin/sh
set -eu
: "${SAKHI_ENV_FILE:?Set SAKHI_ENV_FILE}"
echo 'Stop public traffic. Restore the previous reviewed application checkout and its matching images.'
echo 'Check migration compatibility; restore a verified backup in an isolated database if needed.'
echo 'No database downgrade or restore is performed automatically.'

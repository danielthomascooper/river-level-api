select
    md5(concat_ws('|', sent_at, area_code, severity, is_update, area_name)) as message_id,
    sent_at, area_code, severity, is_update
from {{ ref('stg_flood_messages') }}

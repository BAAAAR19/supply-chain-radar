SELECT package, month, sample_day, sampled_downloads, est_downloads
FROM {{ source('raw', 'pypi_downloads_monthly') }}

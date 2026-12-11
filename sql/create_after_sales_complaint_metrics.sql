CREATE TABLE IF NOT EXISTS result_after_sales_complaint (
  result_id BIGINT PRIMARY KEY AUTO_INCREMENT,
  metric_run_id VARCHAR(80) NOT NULL,
  metric_code VARCHAR(120) NOT NULL,
  dimension_type VARCHAR(120) NOT NULL,
  dimension_value LONGTEXT NOT NULL,
  dimension_value_hash CHAR(64) GENERATED ALWAYS AS (SHA2(dimension_value,256)) STORED,
  month VARCHAR(255) GENERATED ALWAYS AS (JSON_UNQUOTE(JSON_EXTRACT(dimension_value,'$.month'))) STORED,
  city VARCHAR(255) GENERATED ALWAYS AS (JSON_UNQUOTE(JSON_EXTRACT(dimension_value,'$.city'))) STORED,
  assurance_level VARCHAR(255) GENERATED ALWAYS AS (JSON_UNQUOTE(JSON_EXTRACT(dimension_value,'$.level'))) STORED,
  reason_category VARCHAR(255) GENERATED ALWAYS AS (JSON_UNQUOTE(JSON_EXTRACT(dimension_value,'$.category'))) STORED,
  numerator DOUBLE,
  denominator DOUBLE,
  metric_value DOUBLE,
  UNIQUE KEY uk_result_dimension(metric_run_id,metric_code,dimension_type,dimension_value_hash),
  FOREIGN KEY(metric_run_id) REFERENCES metric_run(metric_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS after_sales_complaint_audit (
  metric_run_id VARCHAR(80) PRIMARY KEY,
  report_month CHAR(7) NOT NULL,
  result_json LONGTEXT NOT NULL,
  FOREIGN KEY(metric_run_id) REFERENCES metric_run(metric_run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

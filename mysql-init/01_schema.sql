CREATE DATABASE IF NOT EXISTS intake_db;
GRANT ALL PRIVILEGES ON intake_db.* TO 'nophi'@'%';
FLUSH PRIVILEGES;
USE intake_db;

-- Raw EDI / claim intake staging
CREATE TABLE IF NOT EXISTS patients (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    first_name    VARCHAR(100),
    last_name     VARCHAR(100),
    ssn           VARCHAR(20),
    dob           DATE,
    email         VARCHAR(255),
    phone         VARCHAR(30),
    address       VARCHAR(255),
    city          VARCHAR(100),
    state         CHAR(2),
    zip           VARCHAR(10),
    member_id     VARCHAR(30),
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS claims (
    id            INT AUTO_INCREMENT PRIMARY KEY,
    patient_id    INT,
    claim_id      VARCHAR(30),
    npi           VARCHAR(20),
    amount        DECIMAL(10,2),
    status        VARCHAR(20),
    service_date  DATE,
    notes         TEXT,
    FOREIGN KEY (patient_id) REFERENCES patients(id)
);

CREATE TABLE IF NOT EXISTS free_text_notes (
    id         INT AUTO_INCREMENT PRIMARY KEY,
    patient_id INT,
    note       TEXT,
    FOREIGN KEY (patient_id) REFERENCES patients(id)
);

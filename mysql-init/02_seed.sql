USE intake_db;

INSERT INTO patients (first_name, last_name, ssn, dob, email, phone, address, city, state, zip, member_id) VALUES
('Alice',   'Johnson',  '123-45-6789', '1985-03-12', 'alice.johnson@example.com',  '(555) 867-5309', '123 Maple St',   'Springfield',  'IL', '62701', 'MEM-100001'),
('Bob',     'Martinez', '234-56-7890', '1972-07-04', 'bob.martinez@example.com',   '555.234.5678',   '456 Oak Ave',    'Shelbyville',  'IL', '62565', 'MEM-100002'),
('Carol',   'Lee',      '345-67-8901', '1990-11-22', 'carol.lee@example.com',      '(312) 555-0192', '789 Pine Rd',    'Chicago',      'IL', '60601', 'MEM-100003'),
('David',   'Kim',      '456-78-9012', '1965-01-30', 'david.kim@example.com',      '+1-800-555-1234', '101 Elm St',   'Peoria',       'IL', '61602', 'MEM-100004'),
('Eve',     'Nguyen',   '567-89-0123', '2000-08-15', 'eve.nguyen@example.com',     '773-555-9876',   '202 Birch Blvd', 'Rockford',     'IL', '61101', 'MEM-100005');

INSERT INTO claims (patient_id, claim_id, npi, amount, status, service_date, notes) VALUES
(1, 'CLM-2024-001', '1234567890', 250.00, 'APPROVED', '2024-01-15', 'Routine checkup'),
(2, 'CLM-2024-002', '0987654321', 1200.50, 'PENDING',  '2024-02-20', 'MRI scan - lower back'),
(3, 'CLM-2024-003', '1122334455', 75.00,  'APPROVED', '2024-03-05', 'Lab work'),
(4, 'CLM-2024-004', '5544332211', 3400.00,'DENIED',   '2024-04-10', 'Surgery - knee'),
(5, 'CLM-2024-005', '9988776655', 150.00, 'APPROVED', '2024-05-18', 'Annual physical');

-- Notes that contain raw PHI in free text — exercises Layer 2 regex redaction
INSERT INTO free_text_notes (patient_id, note) VALUES
(1, 'Patient Alice called on 03/12/1985. Her SSN is 123-45-6789. Contact: alice.johnson@example.com'),
(2, 'Follow up with bob.martinez@example.com or call 555.234.5678. DOB: 07/04/1972.'),
(3, 'Billing note: card ending 4111 1111 1111 1111 on file. Member since 11/22/1990.'),
(4, 'Patient social: 456-78-9012. Claim submitted under NPI 5544332211.'),
(5, 'Emergency contact reachable at +1-800-555-1234. Secondary email: eve.nguyen@example.com');

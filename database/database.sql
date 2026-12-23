
DROP DATABASE IF EXISTS lifelink_db;
CREATE DATABASE lifelink_db;
USE lifelink_db;

CREATE TABLE Admin (
    admin_id      INT AUTO_INCREMENT PRIMARY KEY,
    username      VARCHAR(50)  NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    full_name     VARCHAR(100) NOT NULL,
    email         VARCHAR(100) NOT NULL UNIQUE,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE Donors (
    donor_id          INT AUTO_INCREMENT PRIMARY KEY,
    name              VARCHAR(100) NOT NULL,
    age               INT NOT NULL,
    gender            VARCHAR(10)  NOT NULL,
    phone             VARCHAR(15)  NOT NULL UNIQUE,
    address           VARCHAR(255) NOT NULL,
    blood_group       VARCHAR(3)   NOT NULL,
    registration_date DATE NOT NULL DEFAULT (CURRENT_DATE),
    CONSTRAINT chk_donor_age    CHECK (age >= 18 AND age <= 65),
    CONSTRAINT chk_donor_gender CHECK (gender IN ('Male','Female','Other')),
    CONSTRAINT chk_donor_group  CHECK (blood_group IN ('A+','A-','B+','B-','AB+','AB-','O+','O-'))
);

CREATE TABLE Recipients (
    recipient_id INT AUTO_INCREMENT PRIMARY KEY,
    name         VARCHAR(100) NOT NULL,
    age          INT NOT NULL,
    gender       VARCHAR(10)  NOT NULL,
    phone        VARCHAR(15)  NOT NULL UNIQUE,
    address      VARCHAR(255) NOT NULL,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_recipient_age    CHECK (age > 0),
    CONSTRAINT chk_recipient_gender CHECK (gender IN ('Male','Female','Other'))
);

CREATE TABLE IF NOT EXISTS Users (
    user_id       INT AUTO_INCREMENT PRIMARY KEY,
    full_name     VARCHAR(100) NOT NULL,
    email         VARCHAR(100) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role          VARCHAR(10)  NOT NULL,
    phone         VARCHAR(15)  NOT NULL UNIQUE,
    created_at    TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT chk_user_role CHECK (role IN ('donor', 'patient'))
);

CREATE TABLE Blood_Inventory (
    inventory_id    INT AUTO_INCREMENT PRIMARY KEY,
    blood_group     VARCHAR(3) NOT NULL UNIQUE,
    available_units INT NOT NULL DEFAULT 0,
    last_updated    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CONSTRAINT chk_inv_group CHECK (blood_group IN ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    CONSTRAINT chk_inv_units CHECK (available_units >= 0)
);

CREATE TABLE Donations (
    donation_id   INT AUTO_INCREMENT PRIMARY KEY,
    donor_id      INT NOT NULL,
    blood_group   VARCHAR(3) NOT NULL,
    units_donated INT NOT NULL,
    donation_date DATE NOT NULL DEFAULT (CURRENT_DATE),
    status        VARCHAR(20) NOT NULL DEFAULT 'Completed',
    CONSTRAINT fk_donation_donor  FOREIGN KEY (donor_id) REFERENCES Donors(donor_id),
    CONSTRAINT chk_donation_units CHECK (units_donated > 0),
    CONSTRAINT chk_donation_group CHECK (blood_group IN ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    CONSTRAINT chk_donation_status CHECK (status IN ('Completed','Pending','Rejected'))
);

CREATE TABLE Blood_Requests (
    request_id            INT AUTO_INCREMENT PRIMARY KEY,
    recipient_id          INT NOT NULL,
    blood_group_requested VARCHAR(3) NOT NULL,
    units_required        INT NOT NULL,
    request_date          DATE NOT NULL DEFAULT (CURRENT_DATE),
    status                VARCHAR(20) NOT NULL DEFAULT 'Pending',
    CONSTRAINT fk_request_recipient FOREIGN KEY (recipient_id) REFERENCES Recipients(recipient_id),
    CONSTRAINT chk_request_group  CHECK (blood_group_requested IN ('A+','A-','B+','B-','AB+','AB-','O+','O-')),
    CONSTRAINT chk_request_units  CHECK (units_required > 0),
    CONSTRAINT chk_request_status CHECK (status IN ('Pending','Approved','Rejected'))
);

CREATE INDEX idx_donors_blood_group ON Donors(blood_group);
CREATE INDEX idx_requests_group     ON Blood_Requests(blood_group_requested);
CREATE INDEX idx_requests_status    ON Blood_Requests(status);
CREATE INDEX idx_donations_donor    ON Donations(donor_id);


DELIMITER //


CREATE TRIGGER trg_donation_check_group
BEFORE INSERT ON Donations
FOR EACH ROW
BEGIN
    IF NOT EXISTS (SELECT 1 FROM Donors
                   WHERE donor_id = NEW.donor_id AND blood_group = NEW.blood_group) THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Donation blood group does not match the donor';
    END IF;
END//


CREATE TRIGGER trg_donation_add_stock
AFTER INSERT ON Donations
FOR EACH ROW
BEGIN
    IF NEW.status = 'Completed' THEN
        UPDATE Blood_Inventory
        SET available_units = available_units + NEW.units_donated,
            last_updated = CURRENT_TIMESTAMP
        WHERE blood_group = NEW.blood_group;
    END IF;
END//

CREATE TRIGGER trg_donation_approve_stock
AFTER UPDATE ON Donations
FOR EACH ROW
BEGIN
    IF OLD.status = 'Pending' AND NEW.status = 'Completed' THEN
        UPDATE Blood_Inventory
        SET available_units = available_units + NEW.units_donated,
            last_updated = CURRENT_TIMESTAMP
        WHERE blood_group = NEW.blood_group;
    END IF;
END//

CREATE TRIGGER trg_inventory_no_negative
BEFORE UPDATE ON Blood_Inventory
FOR EACH ROW
BEGIN
    IF NEW.available_units < 0 THEN
        SIGNAL SQLSTATE '45000'
            SET MESSAGE_TEXT = 'Available units cannot be negative';
    END IF;
END//


CREATE PROCEDURE ApproveBloodRequest(IN p_request_id INT, OUT p_message VARCHAR(255))
proc: BEGIN
    DECLARE v_group  VARCHAR(3)  DEFAULT NULL;
    DECLARE v_units  INT         DEFAULT NULL;
    DECLARE v_status VARCHAR(20) DEFAULT NULL;

    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        SET p_message = 'Error: database error, transaction rolled back';
    END;

    START TRANSACTION;


    SELECT blood_group_requested, units_required, status
    INTO v_group, v_units, v_status
    FROM Blood_Requests
    WHERE request_id = p_request_id
    FOR UPDATE;

    IF v_status IS NULL THEN
        ROLLBACK;
        SET p_message = 'Error: request not found';
        LEAVE proc;
    END IF;

    IF v_status <> 'Pending' THEN
        ROLLBACK;
        SET p_message = CONCAT('Error: request is already ', v_status);
        LEAVE proc;
    END IF;

    UPDATE Blood_Inventory
    SET available_units = available_units - v_units
    WHERE blood_group = v_group AND available_units >= v_units;

    IF ROW_COUNT() = 0 THEN
        ROLLBACK;
        SET p_message = CONCAT('Error: insufficient stock for ', v_group);
        LEAVE proc;
    END IF;

    UPDATE Blood_Requests
    SET status = 'Approved'
    WHERE request_id = p_request_id AND status = 'Pending';

    IF ROW_COUNT() = 0 THEN
        ROLLBACK;
        SET p_message = 'Error: could not update request status';
        LEAVE proc;
    END IF;

    COMMIT;
    SET p_message = 'Success: request approved';
END//

DELIMITER ;

CREATE VIEW vw_donor_donation_history AS
SELECT d.donor_id, d.name AS donor_name, d.phone, d.blood_group,
       dn.donation_id, dn.units_donated, dn.donation_date, dn.status
FROM Donors d
INNER JOIN Donations dn ON dn.donor_id = d.donor_id;

CREATE VIEW vw_blood_requests_details AS
SELECT br.request_id, r.recipient_id, r.name AS recipient_name, r.phone,
       br.blood_group_requested, br.units_required, br.request_date, br.status
FROM Blood_Requests br
INNER JOIN Recipients r ON r.recipient_id = br.recipient_id;


INSERT INTO Admin (username, password_hash, full_name, email) VALUES
('admin', 'pbkdf2:sha256:1000000$XzrL0OQQxESHR2DQ$52482979fe2d776758f712bd2f5d90cc25ee6a640df71557aee864dd13e74a46', 'LifeLink Administrator', 'admin@lifelink.example');

INSERT INTO Donors (name, age, gender, phone, address, blood_group, registration_date) VALUES
('Arjun Rao',    24, 'Male',   '9000000001', 'Basavanagudi, Bengaluru', 'A+',  '2026-01-10'),
('Sneha Iyer',   29, 'Female', '9000000002', 'Jayanagar, Bengaluru',    'O+',  '2026-02-05'),
('Rahul Sharma', 35, 'Male',   '9000000003', 'Indiranagar, Bengaluru',  'B+',  '2026-02-18'),
('Priya Nair',   22, 'Female', '9000000004', 'Malleshwaram, Bengaluru', 'AB+', '2026-03-02'),
('Kiran Gowda',  41, 'Male',   '9000000005', 'Vijayanagar, Bengaluru',  'O-',  '2026-03-20'),
('Meera Joshi',  31, 'Female', '9000000006', 'HSR Layout, Bengaluru',   'A-',  '2026-04-11'),
('Imran Khan',   27, 'Male',   '9000000007', 'BTM Layout, Bengaluru',   'B-',  '2026-05-07'),
('Divya Shetty', 38, 'Female', '9000000008', 'Hebbal, Bengaluru',       'AB-', '2026-06-15'),
('Vikram Singh', 45, 'Male',   '9000000009', 'Whitefield, Bengaluru',   'O+',  '2026-07-01'),
('Ananya Das',   20, 'Female', '9000000010', 'Koramangala, Bengaluru',  'A+',  '2026-08-09');

INSERT INTO Recipients (name, age, gender, phone, address) VALUES
('Suresh Kumar',  52, 'Male',   '9100000001', 'Banashankari, Bengaluru'),
('Lakshmi Devi',  60, 'Female', '9100000002', 'Rajajinagar, Bengaluru'),
('Nikhil Reddy',  19, 'Male',   '9100000003', 'Marathahalli, Bengaluru'),
('Fatima Sheikh', 33, 'Female', '9100000004', 'Frazer Town, Bengaluru'),
('Ramesh Babu',   47, 'Male',   '9100000005', 'Yelahanka, Bengaluru'),
('Pooja Hegde',    8, 'Female', '9100000006', 'JP Nagar, Bengaluru'),
('George Mathew', 66, 'Male',   '9100000007', 'Ulsoor, Bengaluru');


INSERT INTO Blood_Inventory (blood_group, available_units) VALUES
('A+',12), ('A-',4), ('B+',9), ('B-',1), ('AB+',5), ('AB-',1), ('O+',14), ('O-',2);

INSERT INTO Donations (donor_id, blood_group, units_donated, donation_date, status) VALUES
(1,'A+', 1,'2026-09-03','Completed'),
(2,'O+', 1,'2026-09-12','Completed'),
(3,'B+', 2,'2026-09-25','Completed'),
(4,'AB+',1,'2026-10-04','Completed'),
(5,'O-', 1,'2026-10-19','Completed'),
(6,'A-', 1,'2026-11-02','Completed'),
(9,'O+', 2,'2026-11-21','Completed'),
(10,'A+',1,'2026-12-05','Completed'),
(7,'B-', 1,'2026-12-18','Pending');

INSERT INTO Blood_Requests (recipient_id, blood_group_requested, units_required, request_date, status) VALUES
(1,'A+',  2,'2026-12-20','Pending'),   
(2,'AB-',10,'2026-12-21','Pending'),    
(3,'O+',  2,'2026-11-10','Approved'),
(4,'B+',  1,'2026-11-18','Approved'),
(5,'O-',  4,'2026-12-01','Rejected'),
(6,'O+',  1,'2026-12-22','Pending'),
(7,'B-',  3,'2026-12-08','Rejected');
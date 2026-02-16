**mysql**
mysql -uroot -p

CREATE USER 'root'@'192.168.1.7' IDENTIFIED BY '你的密码';
GRANT ALL PRIVILEGES ON aya.* TO 'root'@'192.168.1.7';
FLUSH PRIVILEGES;


**neo4j**   
config 修改ip
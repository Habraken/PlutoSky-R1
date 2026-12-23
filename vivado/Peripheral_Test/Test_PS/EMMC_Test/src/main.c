#include "stdio.h"
#include "sleep.h"
#include "xparameters.h"
#include "xil_printf.h"
#include "xstatus.h"
#include "ff.h"


#define FILE_NAME "OSS.txt"						//File name
const char Test_Char[30] = "hello sd card test";//Test string
static FATFS fatfs;								//File system

int platform_init_fs()
{
	FRESULT status;
	TCHAR *path = "0:/";
	BYTE work[FF_MAX_SS];
	//Mount the file system
	status = f_mount(&fatfs, path, 1);
	if(status != FR_OK)
	{
		xil_printf("Volume is not formated;formating FAT\r\n");
		//Format the SD card (FAT32)
		status = f_mkfs(path, FM_FAT32, 0, work, sizeof work);
		if(status != FR_OK)
		{
			xil_printf("Unable to format Fatfs\r\n");
			return -1;
		}
		//Mount again after formatting
		status = f_mount(&fatfs, path, 1);
		if(status != FR_OK)
		{
			xil_printf("Unable to format Fatfs\r\n");
			return -1;
		}
	}
	return 0;
}

int EMMC_mount()
{
	FRESULT status;
	status = platform_init_fs();
	if(status==-1)
	{
		xil_printf("ERROR:f_mount return %d!\r\n",status);
		return XST_FAILURE;
	}
	return XST_SUCCESS;
}

int EMMC_write_data(char *file_Name,u32 src_addr,u32 byte_len)
{
	FIL fil;		//File object
	UINT bw;		//Bytes written by f_write
	//Open the file, create it if missing
	f_open(&fil, file_Name, FA_CREATE_ALWAYS | FA_WRITE);
	//Move the read/write pointer
	f_lseek(&fil, 0);
	//Write data to the file
	f_write(&fil, (void*)src_addr, byte_len, &bw);
	//Close the file
	f_close(&fil);
	return 0;
}

//Read data from the card
int EMMC_read_data(char *file_Name,u32 src_addr,u32 byte_len)
{
	FIL fil;		//File object
	UINT br;		//Bytes read by f_read
	//Open the file read-only
	f_open(&fil, file_Name, FA_READ);
	//Move the read/write pointer
	f_lseek(&fil, 0);
	//Read data from the file
	f_read(&fil, (void*)src_addr, byte_len, &br);
	//Close the file
	f_close(&fil);
	return 0;
}


int main()
{
	int status,len;
	char dest_str[30] = "";
	status = EMMC_mount();
	if(status!=XST_SUCCESS)
	{
		xil_printf("Failed to open EMMC\r\n");
		return 0;
	}
	else
	{
		xil_printf("Success to open EMMC\r\n");
	}

	//Write/read test
	len = strlen(Test_Char);		//String length
	//Write data to the card
	EMMC_write_data(FILE_NAME, (u32)Test_Char, len);
	//Read data from the card
	EMMC_read_data(FILE_NAME, (u32)dest_str, len);

	//Check the data
	if(strcmp(Test_Char,dest_str) == 0)
	{
		xil_printf("src_str is equal to dest_str,EMMC test success\r\n");
	}
	else
	{
		xil_printf("src_str is not equal to dest_str,EMMC test failed\r\n");
	}

	while(1)
	{
		printf("Hello\r\n");
		sleep(1);
	}
	return 0;
}
